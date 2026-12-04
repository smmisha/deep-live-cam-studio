"""Runtime environment bootstrap for accelerators (CUDA, OpenVINO, FFmpeg)."""

from __future__ import annotations

import os
import sys

_CONFIGURED = False


def configure_accelerator_runtime(project_root: str | None = None) -> None:
    """Register native library paths before ONNX Runtime creates any session.

    Safe and idempotent to call multiple times from CLI, Desktop UI, tests,
    or the FastAPI backend.
    """
    global _CONFIGURED
    if _CONFIGURED:
        return

    if project_root is None:
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    path_parts = os.environ.get("PATH", "").split(os.pathsep) if os.environ.get("PATH") else []
    if project_root not in path_parts:
        os.environ["PATH"] = project_root + (os.pathsep + os.environ.get("PATH", "") if os.environ.get("PATH") else "")

    if sys.platform == "win32":
        _site_packages = os.path.join(sys.prefix, "Lib", "site-packages")
        _venv_site_packages = os.path.join(project_root, "venv", "Lib", "site-packages")
        seen_sp: set[str] = set()
        for _sp in (_site_packages, _venv_site_packages):
            norm_sp = os.path.normcase(os.path.abspath(_sp))
            if norm_sp in seen_sp or not os.path.isdir(_sp):
                continue
            seen_sp.add(norm_sp)
            _candidate_dirs = []
            _torch_lib = os.path.join(_sp, "torch", "lib")
            if os.path.isdir(_torch_lib):
                _candidate_dirs.append(_torch_lib)
            _nvidia_dir = os.path.join(_sp, "nvidia")
            if os.path.isdir(_nvidia_dir):
                for _pkg in sorted(os.listdir(_nvidia_dir)):
                    _bin_dir = os.path.join(_nvidia_dir, _pkg, "bin")
                    if os.path.isdir(_bin_dir):
                        _candidate_dirs.append(_bin_dir)
            current_path = os.environ.get("PATH", "").split(os.pathsep)
            for _d in _candidate_dirs:
                if _d not in current_path:
                    os.environ["PATH"] = _d + os.pathsep + os.environ.get("PATH", "")
                    current_path.insert(0, _d)
                try:
                    os.add_dll_directory(_d)
                except (OSError, AttributeError):
                    pass

        try:
            import onnxruntime as ort

            if hasattr(ort, "preload_dlls"):
                ort.preload_dlls()
        except Exception:
            pass

        try:
            from onnxruntime.tools.add_openvino_win_libs import (  # type: ignore[import-untyped]
                add_openvino_libs_to_path,
            )

            add_openvino_libs_to_path()
        except (ImportError, FileNotFoundError):
            pass
        except SystemExit as exc:
            print(f"[startup] OpenVINO DLL registration skipped: {exc}", flush=True)

    elif sys.platform.startswith("linux"):
        import ctypes
        import glob

        _py_lib = f"python{sys.version_info.major}.{sys.version_info.minor}"
        _site_packages_candidates = [
            os.path.join(project_root, "venv", "lib", _py_lib, "site-packages"),
            os.path.join(sys.prefix, "lib", _py_lib, "site-packages"),
        ]
        for _sp in _site_packages_candidates:
            _nvidia_dir = os.path.join(_sp, "nvidia")
            if not os.path.isdir(_nvidia_dir):
                continue
            for _pkg in os.listdir(_nvidia_dir):
                _lib_dir = os.path.join(_nvidia_dir, _pkg, "lib")
                if not os.path.isdir(_lib_dir):
                    continue
                _ldp = os.environ.get("LD_LIBRARY_PATH", "")
                if _lib_dir not in _ldp.split(os.pathsep):
                    os.environ["LD_LIBRARY_PATH"] = _lib_dir + (os.pathsep + _ldp if _ldp else "")
                for _so in sorted(glob.glob(os.path.join(_lib_dir, "lib*.so*"))):
                    try:
                        ctypes.CDLL(_so, mode=ctypes.RTLD_GLOBAL)
                    except OSError:
                        pass
            break

    _CONFIGURED = True
