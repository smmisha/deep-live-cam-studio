import functools
import glob
import mimetypes
import os
import platform
import shutil
import ssl
import subprocess
import urllib
import urllib.request
from pathlib import Path
from typing import Any, List, Tuple
from tqdm import tqdm

import modules.globals

TEMP_FILE = "temp.mp4"
TEMP_DIRECTORY = "temp"


def run_ffmpeg(args: List[str]) -> bool:
    """Run ffmpeg with hardware acceleration and optimized settings."""
    commands = [
        "ffmpeg",
        "-hide_banner",
        "-hwaccel", "auto",
        "-hwaccel_output_format", "auto",
        "-threads", str(modules.globals.execution_threads or 0),
        "-loglevel", modules.globals.log_level,
    ]
    commands.extend(args)
    try:
        subprocess.check_output(commands, stderr=subprocess.STDOUT)
        return True
    except subprocess.CalledProcessError as error:
        output = error.output.decode(errors="ignore").strip()
        if output:
            print(output)
    except Exception as error:
        print(f"ffmpeg execution failed: {error}")
    return False


@functools.lru_cache(maxsize=1)
def get_available_ffmpeg_encoders() -> set[str]:
    """Return the set of video encoder names reported by `ffmpeg -encoders`."""
    try:
        output = subprocess.check_output(
            ["ffmpeg", "-hide_banner", "-encoders"],
            stderr=subprocess.STDOUT,
            timeout=10,
        ).decode(errors="ignore")
    except Exception:
        return set()
    encoders: set[str] = set()
    for line in output.splitlines():
        line = line.strip()
        if not line or line.startswith("-") or line.startswith("Encoders:"):
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith("V"):
            encoders.add(parts[1])
    return encoders


def build_encoder_candidates(
    preferred_encoder: str | None = None,
    execution_providers: List[str] | None = None,
    video_quality: int | None = None,
) -> List[Tuple[str, List[str]]]:
    """Return ordered `(encoder, options)` candidates with safe software fallback."""
    base_encoder = preferred_encoder or "libx264"
    quality = 18 if video_quality is None else int(video_quality)
    providers = execution_providers or []
    available = get_available_ffmpeg_encoders()

    def sw_options_for(enc: str) -> List[str]:
        if enc == "libx265":
            return [
                "-preset", "medium",
                "-crf", str(quality),
                "-x265-params", "log-level=error",
            ]
        if enc == "libvpx-vp9":
            return [
                "-crf", str(quality),
                "-b:v", "0",
                "-cpu-used", "2",
            ]
        return [
            "-preset", "medium",
            "-crf", str(quality),
            "-tune", "film",
        ]

    candidates: List[Tuple[str, List[str]]] = []

    if "CUDAExecutionProvider" in providers:
        if base_encoder == "libx264" and (not available or "h264_nvenc" in available):
            candidates.append((
                "h264_nvenc",
                [
                    "-preset", "p4",
                    "-tune", "hq",
                    "-rc", "vbr",
                    "-cq", str(quality),
                    "-b:v", "0",
                ],
            ))
        elif base_encoder == "libx265" and (not available or "hevc_nvenc" in available):
            candidates.append((
                "hevc_nvenc",
                [
                    "-preset", "p4",
                    "-tune", "hq",
                    "-rc", "vbr",
                    "-cq", str(quality),
                    "-b:v", "0",
                ],
            ))
    elif "DmlExecutionProvider" in providers:
        if base_encoder == "libx264" and "h264_amf" in available:
            candidates.append((
                "h264_amf",
                [
                    "-quality", "quality",
                    "-rc", "vbr_latency",
                    "-qp_i", str(quality),
                    "-qp_p", str(quality),
                ],
            ))
        elif base_encoder == "libx265" and "hevc_amf" in available:
            candidates.append((
                "hevc_amf",
                [
                    "-quality", "quality",
                    "-rc", "vbr_latency",
                    "-qp_i", str(quality),
                    "-qp_p", str(quality),
                ],
            ))

    sw_encoder = base_encoder if base_encoder in ("libx264", "libx265", "libvpx-vp9") else "libx264"
    candidates.append((sw_encoder, sw_options_for(sw_encoder)))
    if sw_encoder != "libx264":
        candidates.append(("libx264", sw_options_for("libx264")))
    return candidates


def has_audio_stream(video_path: str) -> bool:
    """Return True if the video file contains at least one audio stream."""
    if not video_path or not os.path.isfile(video_path):
        return False
    try:
        output = subprocess.check_output(
            [
                "ffprobe",
                "-v", "error",
                "-select_streams", "a:0",
                "-show_entries", "stream=index",
                "-of", "csv=p=0",
                video_path,
            ],
            stderr=subprocess.STDOUT,
            timeout=10,
        ).decode(errors="ignore").strip()
        return bool(output)
    except Exception:
        return False


def detect_fps(target_path: str) -> float:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=r_frame_rate",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        target_path,
    ]
    try:
        output = subprocess.check_output(command).decode().strip().split("/")
        numerator, denominator = map(int, output)
        if denominator > 0:
            return numerator / denominator
    except Exception:
        pass
    return 30.0


def extract_frames(target_path: str) -> None:
    """Extract frames with hardware acceleration and optimized settings."""
    temp_directory_path = get_temp_directory_path(target_path)
    run_ffmpeg(
        [
            "-i", target_path,
            "-vf", "format=rgb24",
            "-vsync", "0",
            os.path.join(temp_directory_path, "%04d.png"),
        ]
    )


def create_video(target_path: str, fps: float = 30.0) -> bool:
    """Create video with hardware-accelerated encoding and software fallback."""
    temp_output_path = get_temp_output_path(target_path)
    temp_directory_path = get_temp_directory_path(target_path)
    candidates = build_encoder_candidates(
        modules.globals.video_encoder,
        modules.globals.execution_providers,
        modules.globals.video_quality,
    )

    for index, (encoder, encoder_options) in enumerate(candidates):
        ffmpeg_args = [
            "-r", str(fps),
            "-i", os.path.join(temp_directory_path, "%04d.png"),
            "-c:v", encoder,
            *encoder_options,
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2,colorspace=bt709:iall=bt601-6-625:fast=1",
            "-y",
            temp_output_path,
        ]
        if run_ffmpeg(ffmpeg_args) and os.path.isfile(temp_output_path):
            return True
        if index < len(candidates) - 1:
            print(f"Encoder '{encoder}' failed, falling back to next candidate...")
    return False


def restore_audio(target_path: str, output_path: str) -> None:
    parent = os.path.dirname(os.path.abspath(output_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    if not has_audio_stream(target_path):
        move_temp(target_path, output_path)
        return
    temp_output_path = get_temp_output_path(target_path)
    done = run_ffmpeg(
        [
            "-i",
            temp_output_path,
            "-i",
            target_path,
            "-c:v",
            "copy",
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-shortest",
            "-y",
            output_path,
        ]
    )
    if not done or not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        move_temp(target_path, output_path)


def get_temp_frame_paths(target_path: str) -> List[str]:
    temp_directory_path = get_temp_directory_path(target_path)
    return sorted(glob.glob(os.path.join(glob.escape(temp_directory_path), "*.png")))


def get_temp_directory_path(target_path: str) -> str:
    target_name, _ = os.path.splitext(os.path.basename(target_path))
    if modules.globals.temp_dir_override:
        return os.path.join(modules.globals.temp_dir_override, target_name or "job")
    target_directory_path = os.path.dirname(target_path)
    return os.path.join(target_directory_path, TEMP_DIRECTORY, target_name or "job")


def get_temp_output_path(target_path: str) -> str:
    temp_directory_path = get_temp_directory_path(target_path)
    return os.path.join(temp_directory_path, TEMP_FILE)


def normalize_output_path(source_path: str | None, target_path: str | None, output_path: str | None) -> Any:
    if source_path and target_path:
        source_name, _ = os.path.splitext(os.path.basename(source_path))
        target_name, target_extension = os.path.splitext(os.path.basename(target_path))
        if output_path is None:
            target_dir = os.path.dirname(os.path.abspath(target_path))
            return os.path.join(target_dir, f"{source_name}-{target_name}{target_extension}")
        if os.path.isdir(output_path):
            return os.path.join(output_path, f"{source_name}-{target_name}{target_extension}")
    return output_path


def create_temp(target_path: str) -> None:
    temp_directory_path = get_temp_directory_path(target_path)
    Path(temp_directory_path).mkdir(parents=True, exist_ok=True)


def move_temp(target_path: str, output_path: str) -> None:
    temp_output_path = get_temp_output_path(target_path)
    if os.path.isfile(temp_output_path):
        parent = os.path.dirname(os.path.abspath(output_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        if os.path.isfile(output_path):
            os.remove(output_path)
        shutil.move(temp_output_path, output_path)


def clean_temp(target_path: str) -> None:
    temp_directory_path = get_temp_directory_path(target_path)
    parent_directory_path = os.path.dirname(temp_directory_path)
    if not modules.globals.keep_frames and os.path.isdir(temp_directory_path):
        shutil.rmtree(temp_directory_path, ignore_errors=True)
    if parent_directory_path and os.path.isdir(parent_directory_path):
        try:
            if not os.listdir(parent_directory_path):
                os.rmdir(parent_directory_path)
        except OSError:
            pass


def has_image_extension(image_path: str) -> bool:
    if not image_path:
        return False
    return os.path.splitext(image_path)[1].lower() in modules.globals.IMAGE_EXTENSIONS


def has_video_extension(video_path: str) -> bool:
    if not video_path:
        return False
    return os.path.splitext(video_path)[1].lower() in modules.globals.VIDEO_EXTENSIONS


def is_image(image_path: str | None) -> bool:
    if image_path and os.path.isfile(image_path):
        if has_image_extension(image_path):
            return True
        mimetype, _ = mimetypes.guess_type(image_path)
        return bool(mimetype and mimetype.startswith("image/"))
    return False


def is_video(video_path: str | None) -> bool:
    if video_path and os.path.isfile(video_path):
        if has_video_extension(video_path):
            return True
        mimetype, _ = mimetypes.guess_type(video_path)
        return bool(mimetype and mimetype.startswith("video/"))
    return False


def conditional_download(download_directory_path: str, urls: List[str]) -> None:
    if not os.path.exists(download_directory_path):
        os.makedirs(download_directory_path)
    for url in urls:
        download_file_path = os.path.join(
            download_directory_path, os.path.basename(url)
        )
        if not os.path.exists(download_file_path):
            request = urllib.request.Request(url)

            ctx = None
            if platform.system().lower() == "darwin":
                ctx = ssl._create_unverified_context()

            response = urllib.request.urlopen(request, context=ctx)
            total = int(response.headers.get("Content-Length", 0))
            with tqdm(
                total=total,
                desc="Downloading",
                unit="B",
                unit_scale=True,
                unit_divisor=1024,
            ) as progress:
                with open(download_file_path, "wb") as f:
                    while True:
                        buffer = response.read(8192)
                        if not buffer:
                            break
                        f.write(buffer)
                        progress.update(len(buffer))


def resolve_relative_path(path: str) -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), path))


def get_video_dimensions(target_path: str) -> tuple:
    """Get video width and height using ffprobe."""
    command = [
        "ffprobe", "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height",
        "-of", "csv=p=0:s=x",
        target_path,
    ]
    output = subprocess.check_output(command).decode().strip()
    width, height = map(int, output.split("x"))
    return width, height


def estimate_frame_count(target_path: str, fps: float = None) -> int:
    """Estimate total frame count from video duration and fps."""
    if fps is None:
        fps = detect_fps(target_path)
    command = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "csv=p=0",
        target_path,
    ]
    try:
        output = subprocess.check_output(command).decode().strip()
        duration = float(output)
        return int(duration * fps)
    except Exception:
        return 0


def _is_valid_image_bytes(data: bytes) -> bool:
    if not data:
        return False
    try:
        import cv2
        import numpy as np

        arr = np.frombuffer(data, dtype=np.uint8)
        if cv2.imdecode(arr, cv2.IMREAD_COLOR) is not None:
            return True
    except Exception:
        pass
    try:
        import io
        from PIL import Image

        with Image.open(io.BytesIO(data)) as img:
            img.load()
            return True
    except Exception:
        return False


def fetch_random_face_bytes(timeout: int = 10) -> bytes:
    """Download a verified random face image from thispersondoesnotexist.com.

    Handles both direct image responses and HTML wrapper pages that embed the
    actual JPEG via `<img src="...">` (e.g. `random-person.jpeg`).
    """
    import re
    import urllib.parse
    import requests

    headers = {"User-Agent": "Mozilla/5.0"}
    candidates = (
        "https://thispersondoesnotexist.com/random-person.jpeg",
        "https://thispersondoesnotexist.com/",
    )

    for url in candidates:
        resp = requests.get(url, headers=headers, timeout=timeout)
        if resp.status_code >= 400:
            continue
        content_type = (resp.headers.get("content-type") or "").lower()
        if content_type.startswith("image/") and _is_valid_image_bytes(resp.content):
            return resp.content
        if "text/html" in content_type or resp.content.lstrip().startswith(b"<"):
            matches = re.findall(
                r'<img[^>]+src=["\']([^"\']+)["\']',
                resp.text,
                flags=re.IGNORECASE,
            )
            for src in matches:
                img_url = urllib.parse.urljoin(resp.url or url, src)
                img_resp = requests.get(img_url, headers=headers, timeout=timeout)
                if img_resp.status_code >= 400:
                    continue
                img_ct = (img_resp.headers.get("content-type") or "").lower()
                if img_ct.startswith("image/") and _is_valid_image_bytes(img_resp.content):
                    return img_resp.content
        if _is_valid_image_bytes(resp.content):
            return resp.content

    raise ValueError(
        "Failed to fetch a valid random face image: remote service returned HTML or non-image data"
    )
