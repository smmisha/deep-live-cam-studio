"""Media upload storage, thumbnail generation, and face cache."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
from fastapi import UploadFile

from .config import (
    FACES_CACHE_DIR,
    UPLOADS_DIR,
    WORKSPACE_DIR,
    ensure_dlc_imported,
    ensure_workspace_dirs,
)

ensure_dlc_imported()

import modules.globals as dlc_globals  # noqa: E402
from modules import engine, imread_unicode  # noqa: E402
from modules.capturer import get_video_frame  # noqa: E402


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _safe_filename(name: str) -> str:
    base = os.path.basename(name or "upload.bin")
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", base).strip()
    return cleaned or "upload.bin"


def _make_thumbnail(media_path: Path, kind: str, thumb_path: Path, max_dim: int = 512) -> None:
    if kind == "image":
        frame = imread_unicode(str(media_path))
    else:
        frame = get_video_frame(str(media_path), 0)
    if frame is None:
        return
    h, w = frame.shape[:2]
    if max(h, w) > max_dim:
        scale = max_dim / max(h, w)
        frame = cv2.resize(
            frame,
            (max(1, int(w * scale)), max(1, int(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 86])
    if ok:
        thumb_path.write_bytes(buf.tobytes())


@dataclass
class StoredMedia:
    media_id: str
    role: str
    filename: str
    kind: str
    file_path: str
    thumb_path: str
    size_bytes: int
    width: int
    height: int
    fps: Optional[float]
    frame_count: Optional[int]
    duration_sec: Optional[float]
    created_at: str

    def to_response_dict(self) -> Dict[str, Any]:
        return {
            "media_id": self.media_id,
            "role": self.role,
            "filename": self.filename,
            "kind": self.kind,
            "size_bytes": self.size_bytes,
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
            "frame_count": self.frame_count,
            "duration_sec": self.duration_sec,
            "file_url": f"/api/media/{self.media_id}/file",
            "thumbnail_url": f"/api/media/{self.media_id}/thumbnail",
            "created_at": self.created_at,
        }


class MediaStorage:
    def __init__(self) -> None:
        ensure_workspace_dirs()
        self._lock = threading.RLock()
        self._media: Dict[str, StoredMedia] = {}
        self._faces_cache: Dict[str, List[Dict[str, Any]]] = {}
        self._index_path = WORKSPACE_DIR / "media_index.json"
        self._load_index()

    def _load_index(self) -> None:
        if not self._index_path.is_file():
            return
        try:
            items = json.loads(self._index_path.read_text(encoding="utf-8"))
            for raw in items:
                if os.path.isfile(raw.get("file_path", "")):
                    item = StoredMedia(**raw)
                    self._media[item.media_id] = item
        except Exception:
            pass

    def _save_index(self) -> None:
        data = [asdict(item) for item in self._media.values()]
        tmp = self._index_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self._index_path)

    def save_bytes(self, content: bytes, filename: str, role: str) -> StoredMedia:
        ensure_workspace_dirs()
        safe_name = _safe_filename(filename)
        ext = os.path.splitext(safe_name)[1].lower()

        if role == "source":
            if ext not in dlc_globals.IMAGE_EXTENSIONS:
                raise ValueError(
                    f"Source face must be an image ({', '.join(dlc_globals.IMAGE_EXTENSIONS)})"
                )
        elif role == "target":
            if ext not in (*dlc_globals.IMAGE_EXTENSIONS, *dlc_globals.VIDEO_EXTENSIONS):
                raise ValueError(
                    f"Unsupported target format '{ext}'. Allowed: "
                    f"{', '.join((*dlc_globals.IMAGE_EXTENSIONS, *dlc_globals.VIDEO_EXTENSIONS))}"
                )
        else:
            raise ValueError(f"Invalid media role: {role}")

        if not content:
            raise ValueError("Uploaded file is empty")

        media_id = uuid.uuid4().hex[:12]
        file_path = UPLOADS_DIR / f"{media_id}{ext}"
        thumb_path = UPLOADS_DIR / f"{media_id}_thumb.jpg"
        file_path.write_bytes(content)

        try:
            meta = engine.inspect_media(str(file_path))
            _make_thumbnail(file_path, meta["kind"], thumb_path)
        except ValueError as exc:
            file_path.unlink(missing_ok=True)
            thumb_path.unlink(missing_ok=True)
            msg = str(exc)
            if "Unable to read image" in msg:
                raise ValueError(
                    f"Unable to read image '{safe_name}': file is corrupted or not a valid image"
                ) from exc
            raise
        except Exception:
            file_path.unlink(missing_ok=True)
            thumb_path.unlink(missing_ok=True)
            raise

        item = StoredMedia(
            media_id=media_id,
            role=role,
            filename=safe_name,
            kind=meta["kind"],
            file_path=str(file_path),
            thumb_path=str(thumb_path) if thumb_path.is_file() else str(file_path),
            size_bytes=len(content),
            width=meta["width"],
            height=meta["height"],
            fps=meta["fps"],
            frame_count=meta["frame_count"],
            duration_sec=meta["duration_sec"],
            created_at=_utc_now(),
        )
        with self._lock:
            self._media[media_id] = item
            self._save_index()
        return item

    async def save_upload(self, upload: UploadFile, role: str) -> StoredMedia:
        content = await upload.read()
        return self.save_bytes(content, upload.filename or "upload.bin", role)

    def get(self, media_id: str) -> StoredMedia:
        with self._lock:
            item = self._media.get(media_id)
            if item is None or not os.path.isfile(item.file_path):
                raise KeyError(f"Media '{media_id}' not found")
            return item

    def list_all(self) -> List[Dict[str, Any]]:
        with self._lock:
            items = sorted(
                self._media.values(),
                key=lambda x: x.created_at,
                reverse=True,
            )
            return [item.to_response_dict() for item in items]

    def delete(self, media_id: str) -> bool:
        with self._lock:
            item = self._media.pop(media_id, None)
            self._faces_cache.pop(media_id, None)
            if item is None:
                return False
            for p in (item.file_path, item.thumb_path):
                try:
                    if p and os.path.isfile(p):
                        os.remove(p)
                except OSError:
                    pass
            face_dir = FACES_CACHE_DIR / media_id
            if face_dir.is_dir():
                shutil.rmtree(face_dir, ignore_errors=True)
            self._save_index()
            return True

    def store_detected_faces(
        self, media_id: str, raw_faces: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        face_dir = FACES_CACHE_DIR / media_id
        if face_dir.is_dir():
            shutil.rmtree(face_dir, ignore_errors=True)
        face_dir.mkdir(parents=True, exist_ok=True)

        cached_records: List[Dict[str, Any]] = []
        public_records: List[Dict[str, Any]] = []
        for f in raw_faces:
            fid = int(f["id"])
            thumb_file = face_dir / f"{fid}.jpg"
            thumb_file.write_bytes(f["thumbnail_jpeg"])
            cached_records.append(
                {
                    "id": fid,
                    "bbox": f["bbox"],
                    "det_score": f["det_score"],
                    "sample_count": f["sample_count"],
                    "embedding": f.get("embedding"),
                    "thumb_path": str(thumb_file),
                }
            )
            public_records.append(
                {
                    "id": fid,
                    "bbox": f["bbox"],
                    "det_score": f["det_score"],
                    "sample_count": f["sample_count"],
                    "thumbnail_url": f"/api/faces/{media_id}/{fid}/thumbnail",
                }
            )
        with self._lock:
            self._faces_cache[media_id] = cached_records
        return public_records

    def get_cached_face_embedding(self, media_id: str, face_id: int) -> Optional[List[float]]:
        with self._lock:
            faces = self._faces_cache.get(media_id, [])
            for f in faces:
                if int(f["id"]) == int(face_id):
                    return f.get("embedding")
        return None

    def get_face_thumb_path(self, media_id: str, face_id: int) -> Path:
        p = FACES_CACHE_DIR / media_id / f"{face_id}.jpg"
        if not p.is_file():
            raise KeyError(f"Face thumbnail not found for {media_id}/{face_id}")
        return p


media_storage = MediaStorage()
