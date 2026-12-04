"""Thread-safe service facade for Deep-Live-Cam processing without GUI dependencies."""

from __future__ import annotations

import os
import shutil
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from modules.runtime_env import configure_accelerator_runtime

configure_accelerator_runtime()

import onnxruntime  # noqa: E402

import modules.core as core  # noqa: E402
import modules.globals  # noqa: E402
from modules import imread_unicode  # noqa: E402
from modules.capturer import get_video_frame, get_video_frame_total  # noqa: E402
from modules.cluster_analysis import find_closest_centroid, find_cluster_centroids  # noqa: E402
from modules.face_analyser import (  # noqa: E402
    _safe_crop,
    detect_many_faces_fast,
    detect_one_face_fast,
    ensure_landmarks,
    get_face_analyser,
    get_many_faces,
    get_one_face,
)
from modules.model_downloader import MODEL_SIZES, is_present  # noqa: E402
from modules.paths import MODELS_DIR  # noqa: E402
from modules.platform_info import accelerator_label  # noqa: E402
from modules.processors.frame.core import (  # noqa: E402
    PROCESSOR_LOCK,
    get_frame_processors_modules,
)
from modules.utilities import (  # noqa: E402
    detect_fps,
    get_available_ffmpeg_encoders,
    get_video_dimensions,
    has_image_extension,
    is_image,
    is_video,
    normalize_output_path,
)

ENGINE_LOCK = threading.RLock()

ENHANCER_KEY_MAP = {
    "none": None,
    "gfpgan": "face_enhancer",
    "gpen256": "face_enhancer_gpen256",
    "gpen512": "face_enhancer_gpen512",
}


@dataclass
class FaceMappingInput:
    target_id: int
    source_path: str
    target_embedding: Optional[List[float]] = None


@dataclass
class ProcessingParams:
    source_path: Optional[str] = None
    target_path: Optional[str] = None
    output_path: Optional[str] = None
    enhancer: str = "none"
    many_faces: bool = False
    map_faces: bool = False
    face_mappings: List[FaceMappingInput] = field(default_factory=list)
    poisson_blend: bool = False
    color_correction: bool = False
    nsfw_filter: bool = False
    opacity: float = 1.0
    sharpness: float = 0.0
    mouth_mask: bool = False
    mouth_mask_size: float = 0.0
    show_mouth_mask_box: bool = False
    keep_fps: bool = True
    keep_audio: bool = True
    keep_frames: bool = False
    video_encoder: str = "libx264"
    video_quality: int = 18
    live_mirror: bool = False
    show_fps: bool = False
    virtual_cam: bool = False
    execution_provider: Optional[str] = None
    execution_threads: Optional[int] = None


def detect_virtual_camera() -> Dict[str, Any]:
    """Check whether pyvirtualcam and a system virtual camera driver are available."""
    import importlib.util
    import sys

    if "pyvirtualcam" in sys.modules:
        pkg_ok = True
    else:
        try:
            pkg_ok = importlib.util.find_spec("pyvirtualcam") is not None
        except ValueError:
            pkg_ok = False
    cameras = list_cameras()
    vcam_names = [
        c["name"]
        for c in cameras
        if any(tok in c["name"].lower() for tok in ("obs virtual", "unity video", "virtual camera"))
    ]
    return {
        "package_installed": pkg_ok,
        "driver_available": len(vcam_names) > 0,
        "device_name": vcam_names[0] if vcam_names else None,
    }


class VirtualCameraSink:
    """Thread-safe lazy writer to pyvirtualcam (e.g. OBS Virtual Camera) with keepalive."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cam: Any = None
        self._size: Optional[Tuple[int, int]] = None
        self._fps: int = 30
        self._latest_frame: Optional[np.ndarray] = None
        self._last_send_t: float = 0.0
        self._keepalive_stop = threading.Event()
        self._keepalive_thread: Optional[threading.Thread] = None
        self.device_name: Optional[str] = None
        self.last_error: Optional[str] = None

    def _start_keepalive(self) -> None:
        if self._keepalive_thread is not None and self._keepalive_thread.is_alive():
            return
        self._keepalive_stop.clear()

        def _loop() -> None:
            while not self._keepalive_stop.wait(0.04):
                with self._lock:
                    if (
                        self._cam is None
                        or self._latest_frame is None
                        or (time.perf_counter() - self._last_send_t) < 0.06
                    ):
                        continue
                    try:
                        self._cam.send(self._latest_frame)
                        self._last_send_t = time.perf_counter()
                    except Exception:
                        pass

        t = threading.Thread(target=_loop, name="vcam-keepalive", daemon=True)
        self._keepalive_thread = t
        t.start()

    def send(self, bgr_frame: np.ndarray, fps: int = 30) -> bool:
        if bgr_frame is None or bgr_frame.size == 0:
            return False
        h, w = bgr_frame.shape[:2]
        target_size = (int(w), int(h))
        frame_bgr = np.ascontiguousarray(bgr_frame[:, :, :3], dtype=np.uint8)

        with self._lock:
            if self._cam is not None and self._size != target_size:
                self._close_locked()

            if self._cam is None:
                try:
                    import pyvirtualcam

                    self._cam = pyvirtualcam.Camera(
                        width=target_size[0],
                        height=target_size[1],
                        fps=fps,
                        fmt=pyvirtualcam.PixelFormat.BGR,
                    )
                    self._size = target_size
                    self._fps = fps
                    self.device_name = getattr(self._cam, "device", "Virtual Camera")
                    self.last_error = None
                except Exception as exc:
                    self.last_error = str(exc)
                    self._cam = None
                    self._size = None
                    self.device_name = None
                    return False

            try:
                self._cam.send(frame_bgr)
                self._latest_frame = frame_bgr
                self._last_send_t = time.perf_counter()
                self.last_error = None
            except Exception as exc:
                self.last_error = str(exc)
                self._close_locked()
                return False

        self._start_keepalive()
        return True

    def _close_locked(self) -> None:
        self._latest_frame = None
        if self._cam is not None:
            try:
                self._cam.close()
            except Exception:
                pass
            self._cam = None
            self._size = None
            self.device_name = None

    def close(self) -> None:
        self._keepalive_stop.set()
        thread = self._keepalive_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=0.5)
        self._keepalive_thread = None
        with self._lock:
            self._close_locked()


def list_cameras() -> List[Dict[str, Any]]:
    """Safely enumerate local cameras without requiring Qt."""
    import platform

    cameras: List[Dict[str, Any]] = []
    if platform.system() == "Windows":
        com_initialized = False
        try:
            import comtypes

            comtypes.CoInitialize()
            com_initialized = True
        except Exception:
            pass
        try:
            from pygrabber.dshow_graph import FilterGraph

            devices = FilterGraph().get_input_devices()
            for idx, name in enumerate(devices):
                cameras.append({"index": idx, "name": name})
        except Exception:
            pass
        finally:
            if com_initialized:
                try:
                    import comtypes

                    comtypes.CoUninitialize()
                except Exception:
                    pass
    elif platform.system() == "Darwin":
        cameras = [{"index": 0, "name": "Camera 0"}, {"index": 1, "name": "Camera 1"}]
    else:
        for i in range(6):
            cap = cv2.VideoCapture(f"/dev/video{i}")
            if cap.isOpened():
                cameras.append({"index": i, "name": f"Camera {i}"})
                cap.release()
    return cameras


def get_diagnostics() -> Dict[str, Any]:
    """Return runtime capabilities, available accelerators, models, and tools."""
    available_raw = onnxruntime.get_available_providers()
    available_short = core.encode_execution_providers(available_raw)
    default_short = core.suggest_default_execution_provider()

    models_status = {}
    for name in ("inswapper_128.onnx", "inswapper_128_fp16.onnx", "gfpgan-1024.onnx", "GPEN-BFR-256.onnx", "GPEN-BFR-512.onnx"):
        full = os.path.join(MODELS_DIR, name)
        exists = os.path.isfile(full)
        models_status[name] = {
            "present": exists,
            "size_bytes": os.path.getsize(full) if exists else 0,
            "expected_bytes": MODEL_SIZES.get(name),
        }

    insightface_dir = os.path.join(os.path.expanduser("~"), ".insightface", "models", "buffalo_l")
    buffalo_members = [n for n in MODEL_SIZES if n.startswith("buffalo_l/")]
    buffalo_ready = all(is_present(m, insightface_dir) for m in buffalo_members)

    return {
        "accelerator": accelerator_label(),
        "default_provider": default_short,
        "available_providers": available_short,
        "onnx_providers": available_raw,
        "ffmpeg_available": shutil.which("ffmpeg") is not None,
        "ffprobe_available": shutil.which("ffprobe") is not None,
        "ffmpeg_encoders": sorted(get_available_ffmpeg_encoders()),
        "models": models_status,
        "insightface_buffalo_l": buffalo_ready,
        "cameras": list_cameras(),
        "virtual_camera": detect_virtual_camera(),
    }


def _configure_globals(
    params: ProcessingParams,
    *,
    temp_dir: Optional[str] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    live_cache: bool = False,
) -> None:
    """Apply `ProcessingParams` to `modules.globals` under `ENGINE_LOCK`."""
    enhancer_key = ENHANCER_KEY_MAP.get((params.enhancer or "none").lower())

    modules.globals.source_path = params.source_path
    modules.globals.target_path = params.target_path
    modules.globals.output_path = params.output_path
    modules.globals.temp_dir_override = temp_dir
    modules.globals.headless = True
    modules.globals.keep_fps = bool(params.keep_fps)
    modules.globals.keep_audio = bool(params.keep_audio)
    modules.globals.keep_frames = bool(params.keep_frames)
    modules.globals.many_faces = bool(params.many_faces)
    modules.globals.map_faces = bool(params.map_faces)
    modules.globals.poisson_blend = bool(params.poisson_blend)
    modules.globals.color_correction = bool(params.color_correction)
    modules.globals.nsfw_filter = bool(params.nsfw_filter)
    modules.globals.opacity = max(0.0, min(1.0, float(params.opacity)))
    modules.globals.sharpness = max(0.0, min(5.0, float(params.sharpness)))
    modules.globals.mouth_mask_size = max(0.0, min(100.0, float(params.mouth_mask_size)))
    modules.globals.mouth_mask = bool(params.mouth_mask or modules.globals.mouth_mask_size > 0)
    modules.globals.show_mouth_mask_box = bool(params.show_mouth_mask_box)
    modules.globals.video_encoder = params.video_encoder or "libx264"
    modules.globals.video_quality = int(params.video_quality if params.video_quality is not None else 18)
    modules.globals.live_mirror = bool(params.live_mirror)
    modules.globals.show_fps = bool(params.show_fps)
    modules.globals.live_enhancer_cache = bool(live_cache)
    modules.globals.progress_callback = progress_cb
    modules.globals.cancel_event = cancel_event

    provider_short = params.execution_provider or core.suggest_default_execution_provider()
    decoded = core.decode_execution_providers([provider_short])
    modules.globals.execution_providers = decoded or ["CPUExecutionProvider"]
    modules.globals.execution_threads = (
        int(params.execution_threads)
        if params.execution_threads
        else core.suggest_execution_threads()
    )

    for key in ("face_enhancer", "face_enhancer_gpen256", "face_enhancer_gpen512"):
        modules.globals.fp_ui[key] = key == enhancer_key

    processors = ["face_swapper"]
    if enhancer_key:
        processors.append(enhancer_key)
    modules.globals.frame_processors = list(processors)

    with PROCESSOR_LOCK:
        from modules.processors.frame import core as frame_core

        frame_core.FRAME_PROCESSORS_MODULES = []
        get_frame_processors_modules(processors)


def _reset_processor_states() -> None:
    from modules.processors.frame import face_enhancer, face_swapper

    face_swapper.reset_state()
    face_enhancer.reset_cache()


def _encode_jpeg(frame: np.ndarray, quality: int = 90) -> bytes:
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("Failed to encode image frame to JPEG")
    return buf.tobytes()


def inspect_media(media_path: str) -> Dict[str, Any]:
    """Return metadata for an image or video file."""
    if is_image(media_path):
        img = imread_unicode(media_path)
        if img is None:
            raise ValueError(f"Unable to read image: {media_path}")
        h, w = img.shape[:2]
        return {
            "kind": "image",
            "width": int(w),
            "height": int(h),
            "fps": None,
            "frame_count": 1,
            "duration_sec": None,
        }
    if is_video(media_path):
        w, h = get_video_dimensions(media_path)
        fps = detect_fps(media_path)
        total = get_video_frame_total(media_path)
        duration = total / fps if fps > 0 and total > 0 else None
        return {
            "kind": "video",
            "width": int(w),
            "height": int(h),
            "fps": round(float(fps), 3),
            "frame_count": int(total),
            "duration_sec": round(float(duration), 3) if duration is not None else None,
        }
    raise ValueError(f"Unsupported media file: {media_path}")


def detect_faces(media_path: str, max_video_samples: int = 24) -> List[Dict[str, Any]]:
    """Detect faces in an image or clustered faces across sampled video frames."""
    with ENGINE_LOCK:
        configure_accelerator_runtime()
        if not modules.globals.execution_providers:
            modules.globals.execution_providers = core.decode_execution_providers(
                [core.suggest_default_execution_provider()]
            ) or ["CPUExecutionProvider"]

        if is_image(media_path):
            frame = imread_unicode(media_path)
            if frame is None:
                raise ValueError(f"Could not read image: {media_path}")
            faces = get_many_faces(frame) or []
            results: List[Dict[str, Any]] = []
            for idx, face in enumerate(faces):
                crop = _safe_crop(frame, face.bbox)
                if crop is None:
                    continue
                results.append(
                    {
                        "id": idx,
                        "bbox": [float(v) for v in face.bbox],
                        "det_score": float(getattr(face, "det_score", 0.0)),
                        "sample_count": 1,
                        "embedding": (
                            face.normed_embedding.tolist()
                            if getattr(face, "normed_embedding", None) is not None
                            else None
                        ),
                        "thumbnail_jpeg": _encode_jpeg(crop, quality=88),
                    }
                )
            return results

        if is_video(media_path):
            cap = cv2.VideoCapture(media_path)
            try:
                if not cap.isOpened():
                    raise ValueError(f"Could not open video: {media_path}")
                total = max(0, int(cap.get(cv2.CAP_PROP_FRAME_COUNT)))
                if total <= 0:
                    indices = [0]
                else:
                    step = max(1, total // max(1, max_video_samples))
                    indices = list(range(0, total, step))[:max_video_samples]

                all_embeddings: List[np.ndarray] = []
                all_records: List[Tuple[Any, np.ndarray]] = []
                for idx in indices:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        continue
                    faces = get_many_faces(frame) or []
                    for face in faces:
                        emb = getattr(face, "normed_embedding", None)
                        if emb is None:
                            continue
                        all_embeddings.append(emb)
                        all_records.append((face, frame))
            finally:
                cap.release()

            if not all_embeddings:
                return []

            centroids = find_cluster_centroids(all_embeddings, max_k=min(10, len(all_embeddings)))
            clusters: Dict[int, List[Tuple[Any, np.ndarray]]] = {
                i: [] for i in range(len(centroids))
            }
            for face, frame in all_records:
                cid, _ = find_closest_centroid(centroids, face.normed_embedding)
                if cid >= 0:
                    clusters[cid].append((face, frame))

            results = []
            for cid, items in clusters.items():
                if not items:
                    continue
                best_face, best_frame = max(
                    items, key=lambda pair: float(getattr(pair[0], "det_score", 0.0))
                )
                crop = _safe_crop(best_frame, best_face.bbox)
                if crop is None:
                    continue
                results.append(
                    {
                        "id": cid,
                        "bbox": [float(v) for v in best_face.bbox],
                        "det_score": float(getattr(best_face, "det_score", 0.0)),
                        "sample_count": len(items),
                        "embedding": [float(v) for v in centroids[cid]],
                        "thumbnail_jpeg": _encode_jpeg(crop, quality=88),
                    }
                )
            return results

        raise ValueError(f"Unsupported media for face detection: {media_path}")


def _populate_face_mappings(params: ProcessingParams, target_frame: Optional[np.ndarray] = None) -> None:
    """Populate `source_target_map` and `simple_map` from API `face_mappings`."""
    modules.globals.source_target_map = []
    modules.globals.simple_map = {}
    if not params.map_faces or not params.face_mappings:
        return

    source_faces: List[Any] = []
    target_embeddings: List[np.ndarray] = []

    detected_target_faces: List[Any] = []
    if target_frame is not None:
        detected_target_faces = get_many_faces(target_frame) or []
    elif params.target_path and is_image(params.target_path):
        img = imread_unicode(params.target_path)
        if img is not None:
            detected_target_faces = get_many_faces(img) or []

    for mapping in params.face_mappings:
        if not mapping.source_path or not os.path.isfile(mapping.source_path):
            continue
        src_img = imread_unicode(mapping.source_path)
        if src_img is None:
            continue
        src_face = get_one_face(src_img)
        if src_face is None:
            continue

        entry: Dict[str, Any] = {
            "id": mapping.target_id,
            "source": {"cv2": src_img, "face": src_face},
        }
        if 0 <= mapping.target_id < len(detected_target_faces):
            tgt_face = detected_target_faces[mapping.target_id]
            entry["target"] = {"face": tgt_face}
            if getattr(tgt_face, "normed_embedding", None) is not None:
                source_faces.append(src_face)
                target_embeddings.append(tgt_face.normed_embedding)
        elif mapping.target_embedding is not None:
            emb = np.asarray(mapping.target_embedding, dtype=np.float32)
            source_faces.append(src_face)
            target_embeddings.append(emb)

        modules.globals.source_target_map.append(entry)

    if source_faces and target_embeddings:
        modules.globals.simple_map = {
            "source_faces": source_faces,
            "target_embeddings": target_embeddings,
        }


def render_preview_frame(
    params: ProcessingParams, frame_number: int = 0
) -> Tuple[bytes, Dict[str, Any]]:
    """Render a single preview frame and return JPEG bytes plus diagnostics."""
    if not params.target_path or not os.path.exists(params.target_path):
        raise FileNotFoundError("Target file does not exist")

    with ENGINE_LOCK:
        _configure_globals(params, live_cache=False)
        _reset_processor_states()
        get_face_analyser()

        if is_image(params.target_path):
            frame = imread_unicode(params.target_path)
            total_frames = 1
        elif is_video(params.target_path):
            total_frames = get_video_frame_total(params.target_path)
            frame = get_video_frame(params.target_path, frame_number)
        else:
            raise ValueError(f"Unsupported target format: {params.target_path}")

        if frame is None:
            raise RuntimeError("Could not decode frame from target media")

        if params.nsfw_filter:
            from modules.predicter import check_and_ignore_nsfw

            if check_and_ignore_nsfw(frame):
                raise ValueError("Target frame rejected by NSFW filter")

        source_face = None
        if params.source_path and os.path.isfile(params.source_path):
            src_img = imread_unicode(params.source_path)
            if src_img is not None:
                source_face = get_one_face(src_img)

        if params.map_faces and params.face_mappings:
            _populate_face_mappings(params, target_frame=frame if is_image(params.target_path) else None)

        processors = get_frame_processors_modules(modules.globals.frame_processors)
        for fp in processors:
            if not fp.pre_start():
                continue
            if params.map_faces and hasattr(fp, "process_frame_v2"):
                frame = fp.process_frame_v2(frame)
            else:
                if source_face is None and fp.NAME == "DLC.FACE-SWAPPER":
                    raise ValueError("No face detected in source image")
                frame = fp.process_frame(source_face, frame)

        _reset_processor_states()
        h, w = frame.shape[:2]
        return _encode_jpeg(frame, quality=92), {
            "width": int(w),
            "height": int(h),
            "frame_number": int(frame_number),
            "total_frames": int(total_frames),
        }


def run_media_job(
    params: ProcessingParams,
    temp_dir: str,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    status_cb: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """Execute a full image or video processing job synchronously under ENGINE_LOCK."""
    if not params.target_path or not os.path.isfile(params.target_path):
        raise FileNotFoundError(f"Target file not found: {params.target_path}")
    if not params.map_faces and (not params.source_path or not os.path.isfile(params.source_path)):
        raise FileNotFoundError(f"Source image not found: {params.source_path}")

    started_at = time.perf_counter()
    os.makedirs(temp_dir, exist_ok=True)

    with ENGINE_LOCK:
        output_path = normalize_output_path(
            params.source_path, params.target_path, params.output_path
        )
        params.output_path = output_path
        _configure_globals(
            params,
            temp_dir=temp_dir,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
            live_cache=False,
        )
        _reset_processor_states()

        if params.map_faces and params.face_mappings:
            _populate_face_mappings(params)
            # In video mode with simple_map from API, avoid disk-heavy pipe skip only if needed:
            # core.start() runs disk pipeline when map_faces=True, or we keep simple_map active.
        else:
            modules.globals.source_target_map = []
            modules.globals.simple_map = {}

        try:
            if status_cb:
                status_cb("Validating processors and models...")
            processors = get_frame_processors_modules(modules.globals.frame_processors)
            for fp in processors:
                if not fp.pre_check():
                    raise RuntimeError(f"Pre-check failed for processor {fp.NAME}")
            if status_cb:
                status_cb("Processing media...")
            ok = core.start()
        finally:
            _reset_processor_states()
            modules.globals.progress_callback = None
            modules.globals.cancel_event = None
            modules.globals.temp_dir_override = None
            modules.globals.source_target_map = []
            modules.globals.simple_map = {}
            if not params.keep_frames and os.path.isdir(temp_dir):
                shutil.rmtree(temp_dir, ignore_errors=True)

        elapsed = round(time.perf_counter() - started_at, 3)
        cancelled = bool(cancel_event is not None and cancel_event.is_set())
        return {
            "success": bool(ok and not cancelled and output_path and os.path.isfile(output_path)),
            "cancelled": cancelled,
            "output_path": output_path,
            "elapsed_sec": elapsed,
        }


class LiveFrameProcessor:
    """Stateful helper for real-time WebSocket frame processing."""

    def __init__(self) -> None:
        self._cached_source_path: Optional[str] = None
        self._cached_source_mtime: float = 0.0
        self._cached_source_face: Any = None
        self._fps_prev_time: float = time.perf_counter()
        self._fps_count: int = 0
        self._fps_value: float = 0.0
        self._vcam_sink = VirtualCameraSink()

    def close(self) -> None:
        with ENGINE_LOCK:
            self._vcam_sink.close()

    def _get_source_face(self, source_path: Optional[str]) -> Any:
        if not source_path or not os.path.isfile(source_path):
            return None
        mtime = os.path.getmtime(source_path)
        if source_path != self._cached_source_path or mtime != self._cached_source_mtime:
            img = imread_unicode(source_path)
            if img is None:
                return None
            self._cached_source_face = get_one_face(img)
            self._cached_source_path = source_path
            self._cached_source_mtime = mtime
        return self._cached_source_face

    def process_jpeg(self, frame_bytes: bytes, params: ProcessingParams) -> Tuple[bytes, Dict[str, Any]]:
        arr = np.frombuffer(frame_bytes, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frame is None:
            raise ValueError("Invalid image bytes for live frame")
        out_bytes, stats = self.process_bgr(frame, params, encode_jpeg=True)
        assert out_bytes is not None
        return out_bytes, stats

    def process_bgr(
        self,
        frame: np.ndarray,
        params: ProcessingParams,
        *,
        encode_jpeg: bool = True,
    ) -> Tuple[Optional[bytes], Dict[str, Any]]:
        if frame is None or frame.size == 0:
            raise ValueError("Invalid BGR frame for live processing")

        t0 = time.perf_counter()
        with ENGINE_LOCK:
            _configure_globals(params, live_cache=True)
            source_face = self._get_source_face(params.source_path)

            if params.live_mirror:
                frame = cv2.flip(frame, 1)

            detected_list: List[Any] = []
            if source_face is not None:
                processors = get_frame_processors_modules(modules.globals.frame_processors)
                if params.many_faces:
                    detected_list = detect_many_faces_fast(frame) or []
                    if detected_list and modules.globals.mouth_mask:
                        ensure_landmarks(frame, detected_list)
                else:
                    one_face = detect_one_face_fast(frame)
                    detected_list = [one_face] if one_face is not None else []
                    if detected_list and modules.globals.mouth_mask:
                        ensure_landmarks(frame, detected_list)

                for fp in processors:
                    if fp.NAME == "DLC.FACE-SWAPPER":
                        bboxes = []
                        if params.many_faces and detected_list:
                            res = frame.copy()
                            for tgt in detected_list:
                                res = fp.swap_face(source_face, tgt, res)
                                if getattr(tgt, "bbox", None) is not None:
                                    bboxes.append(tgt.bbox.astype(int))
                            frame = res
                        elif detected_list:
                            tgt = detected_list[0]
                            frame = fp.swap_face(source_face, tgt, frame)
                            if getattr(tgt, "bbox", None) is not None:
                                bboxes.append(tgt.bbox.astype(int))
                        frame = fp.apply_post_processing(frame, bboxes)
                    else:
                        frame = fp.process_frame(source_face, frame, detected_faces=detected_list)

            now = time.perf_counter()
            self._fps_count += 1
            if now - self._fps_prev_time >= 0.5:
                self._fps_value = self._fps_count / (now - self._fps_prev_time)
                self._fps_count = 0
                self._fps_prev_time = now

            if params.show_fps:
                cv2.putText(
                    frame,
                    f"FPS: {self._fps_value:.1f}",
                    (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    1.0,
                    (0, 255, 0),
                    2,
                )

            if params.virtual_cam:
                vcam_active = self._vcam_sink.send(frame)
            else:
                self._vcam_sink.close()
                vcam_active = False

            out_bytes = _encode_jpeg(frame, quality=85) if encode_jpeg else None

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        stats: Dict[str, Any] = {
            "fps": round(self._fps_value, 1),
            "latency_ms": latency_ms,
            "source_face_detected": source_face is not None,
            "target_faces": len(detected_list),
            "virtual_cam_active": vcam_active,
            "virtual_cam_device": self._vcam_sink.device_name,
        }
        warnings = []
        if params.source_path and source_face is None:
            warnings.append("No face detected in source image")
        if params.virtual_cam and not vcam_active:
            vcam_err = self._vcam_sink.last_error or "Virtual camera driver unavailable"
            if "not found" in vcam_err.lower() or "did you install obs" in vcam_err.lower():
                warnings.append(
                    "OBS Virtual Camera не найдена. Запустите setup_discord_vcam.bat или установите OBS Studio."
                )
            else:
                warnings.append(f"Virtual camera error: {vcam_err}")
        if warnings:
            stats["warning"] = " | ".join(warnings)
        return out_bytes, stats
