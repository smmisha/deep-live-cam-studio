import argparse
import os
import platform
import shutil
import signal
import sys
from typing import List

# Single thread doubles cuda performance - needs to be set before torch import
if any(arg.startswith("--execution-provider") for arg in sys.argv):
    os.environ["OMP_NUM_THREADS"] = "6"
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "2"

try:
    import torch

    HAS_TORCH = True
except ImportError:
    HAS_TORCH = False

import onnxruntime

try:
    import tensorflow

    HAS_TENSORFLOW = True
except ImportError:
    HAS_TENSORFLOW = False

import modules.globals
import modules.metadata
from modules.processors.frame.core import (
    get_frame_processors_modules,
    process_video_in_memory,
)
from modules.runtime_env import configure_accelerator_runtime
from modules.utilities import (
    clean_temp,
    create_temp,
    create_video,
    detect_fps,
    extract_frames,
    get_temp_frame_paths,
    has_image_extension,
    is_image,
    is_video,
    move_temp,
    normalize_output_path,
    restore_audio,
)

if HAS_TORCH and "ROCMExecutionProvider" in modules.globals.execution_providers:
    del torch

import warnings

warnings.filterwarnings("ignore", category=FutureWarning, module="insightface")
if HAS_TORCH:
    warnings.filterwarnings("ignore", category=UserWarning, module="torchvision")


def _get_ui_module():
    """Return `modules.ui` only when needed or already mocked/loaded."""
    existing = sys.modules.get("modules.ui")
    if existing is not None:
        return existing
    if not modules.globals.headless:
        import modules.ui as ui_mod

        return ui_mod
    return None


def _check_nsfw_target(target) -> bool:
    ui_mod = sys.modules.get("modules.ui")
    if ui_mod is not None and hasattr(ui_mod, "check_and_ignore_nsfw"):
        return bool(ui_mod.check_and_ignore_nsfw(target, destroy))
    from modules.predicter import check_and_ignore_nsfw

    if check_and_ignore_nsfw(target, destroy):
        update_status("Processing ignored!")
        return True
    return False


def parse_args() -> None:
    signal.signal(signal.SIGINT, lambda signal_number, frame: destroy())
    program = argparse.ArgumentParser()
    program.add_argument("-s", "--source", help="select an source image", dest="source_path")
    program.add_argument("-t", "--target", help="select an target image or video", dest="target_path")
    program.add_argument("-o", "--output", help="select output file or directory", dest="output_path")
    program.add_argument(
        "--frame-processor",
        help="pipeline of frame processors",
        dest="frame_processor",
        default=["face_swapper"],
        choices=[
            "face_swapper",
            "face_enhancer",
            "face_enhancer_gpen256",
            "face_enhancer_gpen512",
        ],
        nargs="+",
    )
    program.add_argument("--keep-fps", help="keep original fps", dest="keep_fps", action="store_true", default=False)
    program.add_argument("--keep-audio", help="keep original audio", dest="keep_audio", action="store_true", default=True)
    program.add_argument("--keep-frames", help="keep temporary frames", dest="keep_frames", action="store_true", default=False)
    program.add_argument("--many-faces", help="process every face", dest="many_faces", action="store_true", default=False)
    program.add_argument("--nsfw-filter", help="filter the NSFW image or video", dest="nsfw_filter", action="store_true", default=False)
    program.add_argument("--map-faces", help="map source target faces", dest="map_faces", action="store_true", default=False)
    program.add_argument("--mouth-mask", help="mask the mouth region", dest="mouth_mask", action="store_true", default=False)
    program.add_argument("--video-encoder", help="adjust output video encoder", dest="video_encoder", default="libx264", choices=["libx264", "libx265", "libvpx-vp9"])
    program.add_argument("--video-quality", help="adjust output video quality", dest="video_quality", type=int, default=18, choices=range(52), metavar="[0-51]")
    program.add_argument("-l", "--lang", help="Ui language", default="en")
    program.add_argument("--live-mirror", help="The live camera display as you see it in the front-facing camera frame", dest="live_mirror", action="store_true", default=False)
    program.add_argument("--live-resizable", help="The live camera frame is resizable", dest="live_resizable", action="store_true", default=False)
    program.add_argument("--max-memory", help="maximum amount of RAM in GB", dest="max_memory", type=int, default=suggest_max_memory())
    program.add_argument("--execution-provider", help="execution provider", dest="execution_provider", default=[suggest_default_execution_provider()], choices=suggest_execution_providers(), nargs="+")
    program.add_argument("--execution-threads", help="number of execution threads", dest="execution_threads", type=int, default=None)
    program.add_argument("-v", "--version", action="version", version=f"{modules.metadata.name} {modules.metadata.version}")

    program.add_argument("-f", "--face", help=argparse.SUPPRESS, dest="source_path_deprecated")
    program.add_argument("--cpu-cores", help=argparse.SUPPRESS, dest="cpu_cores_deprecated", type=int)
    program.add_argument("--gpu-vendor", help=argparse.SUPPRESS, dest="gpu_vendor_deprecated")
    program.add_argument("--gpu-threads", help=argparse.SUPPRESS, dest="gpu_threads_deprecated", type=int)

    args = program.parse_args()

    modules.globals.source_path = args.source_path
    modules.globals.target_path = args.target_path
    modules.globals.output_path = normalize_output_path(
        modules.globals.source_path, modules.globals.target_path, args.output_path
    )
    modules.globals.frame_processors = args.frame_processor
    modules.globals.headless = bool(
        args.source_path or args.source_path_deprecated or args.target_path or args.output_path
    )
    modules.globals.keep_fps = args.keep_fps
    modules.globals.keep_audio = args.keep_audio
    modules.globals.keep_frames = args.keep_frames
    modules.globals.many_faces = args.many_faces
    modules.globals.mouth_mask = args.mouth_mask
    modules.globals.nsfw_filter = args.nsfw_filter
    modules.globals.map_faces = args.map_faces
    modules.globals.video_encoder = args.video_encoder
    modules.globals.video_quality = args.video_quality
    modules.globals.live_mirror = args.live_mirror
    modules.globals.live_resizable = args.live_resizable
    modules.globals.max_memory = args.max_memory
    modules.globals.execution_providers = decode_execution_providers(args.execution_provider)
    modules.globals.execution_threads = args.execution_threads
    modules.globals.lang = args.lang

    if modules.globals.execution_threads is None:
        modules.globals.execution_threads = suggest_execution_threads()

    for enhancer_key in ("face_enhancer", "face_enhancer_gpen256", "face_enhancer_gpen512"):
        modules.globals.fp_ui[enhancer_key] = enhancer_key in args.frame_processor

    if args.source_path_deprecated:
        print("\033[33mArgument -f and --face are deprecated. Use -s and --source instead.\033[0m")
        modules.globals.source_path = args.source_path_deprecated
        modules.globals.output_path = normalize_output_path(
            args.source_path_deprecated, modules.globals.target_path, args.output_path
        )
    if args.cpu_cores_deprecated:
        print("\033[33mArgument --cpu-cores is deprecated. Use --execution-threads instead.\033[0m")
        modules.globals.execution_threads = args.cpu_cores_deprecated
    if args.gpu_vendor_deprecated == "apple":
        print("\033[33mArgument --gpu-vendor apple is deprecated. Use --execution-provider coreml instead.\033[0m")
        modules.globals.execution_providers = decode_execution_providers(["coreml"])
    if args.gpu_vendor_deprecated == "nvidia":
        print("\033[33mArgument --gpu-vendor nvidia is deprecated. Use --execution-provider cuda instead.\033[0m")
        modules.globals.execution_providers = decode_execution_providers(["cuda"])
    if args.gpu_vendor_deprecated == "amd":
        print("\033[33mArgument --gpu-vendor amd is deprecated. Use --execution-provider rocm instead.\033[0m")
        modules.globals.execution_providers = decode_execution_providers(["rocm"])
    if args.gpu_threads_deprecated:
        print("\033[33mArgument --gpu-threads is deprecated. Use --execution-threads instead.\033[0m")
        modules.globals.execution_threads = args.gpu_threads_deprecated


def encode_execution_providers(execution_providers: List[str]) -> List[str]:
    return [
        execution_provider.replace("ExecutionProvider", "").lower()
        for execution_provider in execution_providers
    ]


def decode_execution_providers(execution_providers: List[str]) -> List[str]:
    available = onnxruntime.get_available_providers()
    return [
        provider
        for provider, encoded_execution_provider in zip(
            available, encode_execution_providers(available)
        )
        if any(
            execution_provider in encoded_execution_provider
            for execution_provider in execution_providers
        )
    ]


def suggest_max_memory() -> int:
    if platform.system().lower() == "darwin":
        return 4
    return 16


def suggest_default_execution_provider() -> str:
    """Pick the best available provider: cuda > rocm > coreml > openvino > dml > cpu."""
    available = encode_execution_providers(onnxruntime.get_available_providers())
    for pref in ("cuda", "rocm", "coreml", "openvino", "dml"):
        if pref in available:
            return pref
    return "cpu"


def suggest_execution_providers() -> List[str]:
    return encode_execution_providers(onnxruntime.get_available_providers())


def suggest_execution_threads() -> int:
    cpu_count = os.cpu_count() or 4
    if "DmlExecutionProvider" in modules.globals.execution_providers:
        return 1
    if "ROCMExecutionProvider" in modules.globals.execution_providers:
        return 1
    if "CUDAExecutionProvider" in modules.globals.execution_providers:
        return 2
    if "OpenVINOExecutionProvider" in modules.globals.execution_providers:
        return 1
    return max(4, min(cpu_count - 2, 16))


def limit_resources() -> None:
    if HAS_TENSORFLOW:
        gpus = tensorflow.config.experimental.list_physical_devices("GPU")
        for gpu in gpus:
            tensorflow.config.experimental.set_memory_growth(gpu, True)
    if modules.globals.max_memory:
        system = platform.system().lower()
        if system == "darwin":
            return
        memory = modules.globals.max_memory * 1024**3
        if system == "windows":
            import ctypes
            from ctypes import wintypes

            try:
                kernel32 = ctypes.windll.kernel32
                kernel32.GetCurrentProcess.restype = wintypes.HANDLE
                kernel32.SetProcessWorkingSetSize.argtypes = [
                    wintypes.HANDLE,
                    ctypes.c_size_t,
                    ctypes.c_size_t,
                ]
                kernel32.SetProcessWorkingSetSize.restype = wintypes.BOOL
                min_ws = min(64 * 1024 * 1024, memory)
                kernel32.SetProcessWorkingSetSize(kernel32.GetCurrentProcess(), min_ws, memory)
            except Exception:
                pass
        else:
            import resource

            resource.setrlimit(resource.RLIMIT_DATA, (memory, memory))


def release_resources() -> None:
    if "CUDAExecutionProvider" in modules.globals.execution_providers and HAS_TORCH:
        try:
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass


def pre_check() -> bool:
    if sys.version_info < (3, 9):
        update_status("Python version is not supported - please upgrade to 3.9 or higher.")
        return False
    if not shutil.which("ffmpeg"):
        update_status("ffmpeg is not installed.")
        return False
    return True


def update_status(message: str, scope: str = "DLC.CORE") -> None:
    print(f"[{scope}] {message}")
    if not modules.globals.headless:
        ui_mod = _get_ui_module()
        if ui_mod is not None and hasattr(ui_mod, "update_status"):
            ui_mod.update_status(message)


def _is_cancelled() -> bool:
    cancel_ev = getattr(modules.globals, "cancel_event", None)
    return bool(cancel_ev is not None and cancel_ev.is_set())


def start() -> bool:
    """Start processing with performance monitoring. Returns True on success."""
    import time

    start_time = time.time()

    if _is_cancelled():
        update_status("Processing cancelled.")
        return False

    processors = get_frame_processors_modules(modules.globals.frame_processors)
    for frame_processor in processors:
        if not frame_processor.pre_start():
            return False
    update_status("Processing...")

    if has_image_extension(modules.globals.target_path):
        if modules.globals.nsfw_filter and _check_nsfw_target(modules.globals.target_path):
            return False
        if not modules.globals.output_path:
            modules.globals.output_path = normalize_output_path(
                modules.globals.source_path, modules.globals.target_path, None
            )
        parent_dir = os.path.dirname(os.path.abspath(modules.globals.output_path))
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)
        try:
            shutil.copy2(modules.globals.target_path, modules.globals.output_path)
        except Exception as e:
            print("Error copying file:", str(e))
        for frame_processor in processors:
            if _is_cancelled():
                update_status("Processing cancelled.")
                return False
            update_status("Progressing...", frame_processor.NAME)
            frame_processor.process_image(
                modules.globals.source_path,
                modules.globals.output_path,
                modules.globals.output_path,
            )
            release_resources()
        if is_image(modules.globals.target_path) and modules.globals.output_path and os.path.isfile(modules.globals.output_path):
            elapsed = time.time() - start_time
            update_status(f"Processing to image succeed! (Time: {elapsed:.2f}s)")
            return True
        update_status("Processing to image failed!")
        return False

    if modules.globals.nsfw_filter and _check_nsfw_target(modules.globals.target_path):
        return False

    if not modules.globals.output_path:
        modules.globals.output_path = normalize_output_path(
            modules.globals.source_path, modules.globals.target_path, None
        )

    if modules.globals.keep_fps:
        update_status("Detecting fps...")
        fps = detect_fps(modules.globals.target_path)
    else:
        fps = 30.0

    video_created = False

    if not modules.globals.map_faces:
        update_status(f"Processing video in-memory at {fps} fps...")
        create_temp(modules.globals.target_path)

        processing_start = time.time()
        video_created = process_video_in_memory(
            modules.globals.source_path,
            modules.globals.target_path,
            fps,
        )
        processing_time = time.time() - processing_start
        release_resources()

        if _is_cancelled():
            clean_temp(modules.globals.target_path)
            update_status("Processing cancelled.")
            return False

        if video_created:
            update_status(f"In-memory processing + encoding completed in {processing_time:.2f}s")

    if not video_created:
        if _is_cancelled():
            clean_temp(modules.globals.target_path)
            update_status("Processing cancelled.")
            return False

        if not modules.globals.map_faces:
            update_status("Falling back to disk-based processing...")

        create_temp(modules.globals.target_path)
        update_status("Extracting frames...")
        extract_frames(modules.globals.target_path)

        temp_frame_paths = get_temp_frame_paths(modules.globals.target_path)
        total_frames = len(temp_frame_paths)
        update_status(
            f"Processing {total_frames} frames with {modules.globals.execution_threads} threads..."
        )

        processing_start = time.time()
        for frame_processor in processors:
            if _is_cancelled():
                clean_temp(modules.globals.target_path)
                update_status("Processing cancelled.")
                return False
            update_status("Progressing...", frame_processor.NAME)
            frame_processor.process_video(modules.globals.source_path, temp_frame_paths)
            release_resources()

        if _is_cancelled():
            clean_temp(modules.globals.target_path)
            update_status("Processing cancelled.")
            return False

        processing_time = time.time() - processing_start
        fps_processing = total_frames / processing_time if processing_time > 0 else 0
        update_status(f"Frame processing completed in {processing_time:.2f}s ({fps_processing:.2f} fps)")

        encoding_start = time.time()
        update_status(f"Creating video with {fps} fps...")
        video_created = create_video(modules.globals.target_path, fps)
        encoding_time = time.time() - encoding_start
        if video_created:
            update_status(f"Video encoding completed in {encoding_time:.2f}s")

    if not video_created:
        update_status("Video encoding failed. No temporary output video was created.")
        clean_temp(modules.globals.target_path)
        return False

    if modules.globals.keep_audio:
        if modules.globals.keep_fps:
            update_status("Restoring audio...")
        else:
            update_status("Restoring audio might cause issues as fps are not kept...")
        restore_audio(modules.globals.target_path, modules.globals.output_path)
    else:
        move_temp(modules.globals.target_path, modules.globals.output_path)

    clean_temp(modules.globals.target_path)

    total_time = time.time() - start_time
    if (
        is_video(modules.globals.target_path)
        and modules.globals.output_path
        and os.path.isfile(modules.globals.output_path)
    ):
        update_status(f"Video processing succeeded! Total time: {total_time:.2f}s")
        return True
    update_status("Processing to video failed!")
    return False


def destroy(to_quit: bool = True) -> None:
    if modules.globals.target_path:
        clean_temp(modules.globals.target_path)
    if to_quit:
        sys.exit(0)


def run() -> None:
    configure_accelerator_runtime()
    parse_args()
    if not pre_check():
        return
    try:
        processors = get_frame_processors_modules(modules.globals.frame_processors)
    except Exception as exc:
        update_status(str(exc))
        return
    for frame_processor in processors:
        if not frame_processor.pre_check():
            return
    limit_resources()
    if modules.globals.headless:
        start()
    else:
        ui_mod = _get_ui_module()
        if ui_mod is not None:
            window = ui_mod.init(start, destroy, modules.globals.lang)
            window.mainloop()
