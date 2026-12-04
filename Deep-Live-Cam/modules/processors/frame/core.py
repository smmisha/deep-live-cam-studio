import importlib
import os
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from types import ModuleType
from typing import Any, Callable, List

import numpy as np
from tqdm import tqdm

import modules
import modules.globals

FRAME_PROCESSORS_MODULES: List[ModuleType] = []
PROCESSOR_LOCK = threading.RLock()
FRAME_PROCESSORS_INTERFACE = [
    "pre_check",
    "pre_start",
    "process_frame",
    "process_image",
    "process_video",
]

ALLOWED_PROCESSORS = {
    "face_swapper",
    "face_enhancer",
    "face_enhancer_gpen256",
    "face_enhancer_gpen512",
}


def _is_cancelled() -> bool:
    cancel_ev = getattr(modules.globals, "cancel_event", None)
    return bool(cancel_ev is not None and cancel_ev.is_set())


def _report_progress(completed: int, total: int) -> None:
    cb = getattr(modules.globals, "progress_callback", None)
    if callable(cb):
        try:
            cb(completed, total)
        except Exception:
            pass


def load_frame_processor_module(frame_processor: str) -> Any:
    if frame_processor not in ALLOWED_PROCESSORS:
        raise ValueError(f"Frame processor {frame_processor} is not allowed")
    try:
        frame_processor_module = importlib.import_module(
            f"modules.processors.frame.{frame_processor}"
        )
    except ImportError as exc:
        raise ImportError(f"Frame processor {frame_processor} not found") from exc

    for method_name in FRAME_PROCESSORS_INTERFACE:
        if not hasattr(frame_processor_module, method_name):
            raise RuntimeError(
                f"Frame processor {frame_processor} is missing required method {method_name}"
            )
    return frame_processor_module


def get_frame_processors_modules(frame_processors: List[str]) -> List[ModuleType]:
    global FRAME_PROCESSORS_MODULES

    with PROCESSOR_LOCK:
        if not FRAME_PROCESSORS_MODULES:
            for frame_processor in frame_processors:
                frame_processor_module = load_frame_processor_module(frame_processor)
                FRAME_PROCESSORS_MODULES.append(frame_processor_module)
        set_frame_processors_modules_from_ui(frame_processors)
        return list(FRAME_PROCESSORS_MODULES)


def set_frame_processors_modules_from_ui(frame_processors: List[str]) -> None:
    global FRAME_PROCESSORS_MODULES
    with PROCESSOR_LOCK:
        current_processor_names = [
            proc.__name__.split(".")[-1] for proc in FRAME_PROCESSORS_MODULES
        ]

        for frame_processor, state in modules.globals.fp_ui.items():
            if state and frame_processor not in current_processor_names:
                try:
                    frame_processor_module = load_frame_processor_module(frame_processor)
                    FRAME_PROCESSORS_MODULES.append(frame_processor_module)
                    if frame_processor not in modules.globals.frame_processors:
                        modules.globals.frame_processors.append(frame_processor)
                    current_processor_names.append(frame_processor)
                except Exception as e:
                    print(
                        f"Warning: Error loading frame processor {frame_processor} requested by UI state: {e}"
                    )

            elif not state and frame_processor in current_processor_names:
                try:
                    module_to_remove = next(
                        (
                            mod
                            for mod in FRAME_PROCESSORS_MODULES
                            if mod.__name__.endswith(f".{frame_processor}")
                        ),
                        None,
                    )
                    if module_to_remove:
                        FRAME_PROCESSORS_MODULES.remove(module_to_remove)
                    if frame_processor in modules.globals.frame_processors:
                        modules.globals.frame_processors.remove(frame_processor)
                    if frame_processor in current_processor_names:
                        current_processor_names.remove(frame_processor)
                except Exception as e:
                    print(f"Warning: Error removing frame processor {frame_processor}: {e}")


def multi_process_frame(
    source_path: str,
    temp_frame_paths: List[str],
    process_frames: Callable[[str, List[str], Any], None],
    progress: Any = None,
) -> None:
    """Process frames in parallel with optimized batching and cancellation."""
    max_workers = max(1, int(modules.globals.execution_threads or 1))
    total = len(temp_frame_paths)
    completed = 0
    batch_size = max(1, min(32, max(1, total // max_workers)))

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        for i in range(0, total, batch_size):
            if _is_cancelled():
                break
            batch = temp_frame_paths[i : i + batch_size]
            futures = [
                executor.submit(process_frames, source_path, [path], progress)
                for path in batch
            ]
            for future in futures:
                try:
                    future.result()
                except Exception as e:
                    print(f"Error processing frame: {e}")
                completed += 1
                _report_progress(completed, total)


def process_video(
    source_path: str,
    frame_paths: list[str],
    process_frames: Callable[[str, List[str], Any], None],
) -> None:
    progress_bar_format = (
        "{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}, {rate_fmt}{postfix}]"
    )
    total = len(frame_paths)
    with tqdm(
        total=total,
        desc="Processing",
        unit="frame",
        dynamic_ncols=True,
        bar_format=progress_bar_format,
    ) as progress:
        progress.set_postfix(
            {
                "execution_providers": modules.globals.execution_providers,
                "execution_threads": modules.globals.execution_threads,
                "max_memory": modules.globals.max_memory,
            }
        )
        multi_process_frame(source_path, frame_paths, process_frames, progress)


def process_video_in_memory(source_path: str, target_path: str, fps: float) -> bool:
    """Process video frames in-memory using FFmpeg pipes, eliminating disk I/O."""
    from modules import imread_unicode
    from modules.face_analyser import get_one_face
    from modules.utilities import (
        build_encoder_candidates,
        estimate_frame_count,
        get_temp_output_path,
        get_video_dimensions,
    )

    temp_output_path = get_temp_output_path(target_path)

    source_face = None
    if source_path and os.path.exists(source_path):
        source_img = imread_unicode(source_path)
        if source_img is not None:
            source_face = get_one_face(source_img)
            del source_img
        if source_face is None:
            print(
                "[DLC.CORE] Warning: No face detected in source image. "
                "Face swapping will be skipped."
            )

    frame_processors = get_frame_processors_modules(modules.globals.frame_processors)
    for fp in frame_processors:
        if hasattr(fp, "reset_state"):
            fp.reset_state()
        elif hasattr(fp, "PREVIOUS_FRAME_RESULT"):
            fp.PREVIOUS_FRAME_RESULT = None

    try:
        width, height = get_video_dimensions(target_path)
    except Exception as e:
        print(f"[DLC.CORE] Failed to get video dimensions: {e}")
        return False

    total_frames = estimate_frame_count(target_path, fps)
    frame_size = width * height * 3

    encoders_to_try = build_encoder_candidates(
        modules.globals.video_encoder,
        modules.globals.execution_providers,
        modules.globals.video_quality,
    )

    for attempt, (enc, enc_opts) in enumerate(encoders_to_try):
        if _is_cancelled():
            return False
        if attempt > 0:
            for fp in frame_processors:
                if hasattr(fp, "reset_state"):
                    fp.reset_state()
                elif hasattr(fp, "PREVIOUS_FRAME_RESULT"):
                    fp.PREVIOUS_FRAME_RESULT = None

        success = _run_pipe_pipeline(
            target_path,
            temp_output_path,
            fps,
            source_face,
            frame_processors,
            width,
            height,
            frame_size,
            total_frames,
            enc,
            enc_opts,
        )
        if success:
            return True
        if _is_cancelled():
            return False
        if attempt < len(encoders_to_try) - 1:
            print(
                f"[DLC.CORE] Encoder '{enc}' failed, retrying with fallback encoder..."
            )

    return False


def _run_pipe_pipeline(
    target_path: str,
    temp_output_path: str,
    fps: float,
    source_face: Any,
    frame_processors: List[Any],
    width: int,
    height: int,
    frame_size: int,
    total_frames: int,
    encoder: str,
    encoder_options: List[str],
) -> bool:
    """Run the FFmpeg-pipe read -> process -> encode pipeline once."""
    from modules.face_analyser import get_one_face

    reader_cmd = [
        "ffmpeg",
        "-hide_banner",
        "-hwaccel", "auto",
        "-i", target_path,
        "-f", "rawvideo",
        "-pix_fmt", "bgr24",
        "-v", "error",
        "-",
    ]

    writer_cmd = [
        "ffmpeg",
        "-hide_banner",
        "-f", "rawvideo",
        "-pix_fmt", "bgr24",
        "-s", f"{width}x{height}",
        "-r", str(fps),
        "-i", "-",
        "-c:v", encoder,
    ]
    writer_cmd.extend(encoder_options)
    writer_cmd.extend(
        [
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2,colorspace=bt709:iall=bt601-6-625:fast=1",
            "-v", "error",
            "-y", temp_output_path,
        ]
    )

    reader = None
    writer = None
    try:
        reader = subprocess.Popen(
            reader_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        writer = subprocess.Popen(
            writer_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE
        )
    except Exception as e:
        print(f"[DLC.CORE] Failed to start FFmpeg pipes: {e}")
        for proc in (reader, writer):
            if proc:
                try:
                    proc.kill()
                except Exception:
                    pass
        return False

    processed_count = 0
    bar_fmt = (
        "{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}, {rate_fmt}{postfix}]"
    )

    def _read_next_frame():
        raw = reader.stdout.read(frame_size)
        if len(raw) != frame_size:
            return None
        return np.frombuffer(raw, dtype=np.uint8).reshape((height, width, 3)).copy()

    try:
        with tqdm(
            total=total_frames,
            desc="Processing",
            unit="frame",
            dynamic_ncols=True,
            bar_format=bar_fmt,
        ) as progress:
            progress.set_postfix(
                {
                    "execution_providers": modules.globals.execution_providers,
                    "threads": modules.globals.execution_threads,
                    "mode": "in-memory",
                }
            )

            use_pipeline = not modules.globals.many_faces
            with ThreadPoolExecutor(max_workers=1) as detect_executor:
                current_frame = _read_next_frame()
                pending_detect = (
                    detect_executor.submit(get_one_face, current_frame)
                    if (use_pipeline and current_frame is not None)
                    else None
                )

                while current_frame is not None:
                    if _is_cancelled():
                        return False

                    # Read & start detection for frame N+1 while processing frame N,
                    # ensuring frame N gets its OWN exact detection (no 1-frame lag).
                    if use_pipeline:
                        target_face = pending_detect.result() if pending_detect is not None else None
                        next_frame = _read_next_frame()
                        pending_detect = (
                            detect_executor.submit(get_one_face, next_frame)
                            if next_frame is not None
                            else None
                        )
                    else:
                        target_face = None
                        next_frame = _read_next_frame()

                    frame = current_frame
                    for fp in frame_processors:
                        try:
                            frame = fp.process_frame(source_face, frame, target_face=target_face)
                        except TypeError:
                            frame = fp.process_frame(source_face, frame)

                    writer.stdin.write(frame.tobytes())
                    processed_count += 1
                    progress.update(1)
                    _report_progress(processed_count, max(total_frames, processed_count))

                    current_frame = next_frame

        writer.stdin.close()
        writer.wait()
        reader.wait()

        if writer.returncode != 0:
            stderr_out = writer.stderr.read().decode(errors="ignore").strip()
            if stderr_out:
                print(f"[DLC.CORE] FFmpeg encoder error: {stderr_out}")
            return False

        return processed_count > 0 and os.path.isfile(temp_output_path)

    except BrokenPipeError:
        print("[DLC.CORE] FFmpeg pipe broken (encoder may not be available).")
        return False
    except Exception as e:
        print(f"[DLC.CORE] In-memory processing error: {e}")
        return False
    finally:
        for proc in (reader, writer):
            if proc:
                try:
                    proc.kill()
                except Exception:
                    pass
