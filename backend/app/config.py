"""Backend configuration and Deep-Live-Cam engine path bootstrap."""

from __future__ import annotations

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # M:\Projectorium\deep-live-cam
DLC_ROOT = BASE_DIR / "Deep-Live-Cam"
BACKEND_ROOT = BASE_DIR / "backend"
WORKSPACE_DIR = BACKEND_ROOT / ".workspace"
UPLOADS_DIR = WORKSPACE_DIR / "uploads"
OUTPUTS_DIR = WORKSPACE_DIR / "outputs"
TEMP_DIR = WORKSPACE_DIR / "temp"
FACES_CACHE_DIR = WORKSPACE_DIR / "faces"
FRONTEND_DIST_DIR = BASE_DIR / "frontend" / "dist"


def ensure_dlc_imported() -> None:
    """Add Deep-Live-Cam to sys.path and initialize CUDA/OpenVINO runtime."""
    dlc_str = str(DLC_ROOT)
    if dlc_str not in sys.path:
        sys.path.insert(0, dlc_str)

    from modules.runtime_env import configure_accelerator_runtime

    configure_accelerator_runtime(dlc_str)


def ensure_workspace_dirs() -> None:
    for d in (WORKSPACE_DIR, UPLOADS_DIR, OUTPUTS_DIR, TEMP_DIR, FACES_CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)
