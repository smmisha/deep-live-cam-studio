"""Unit and smoke tests for standalone Web Studio app launcher."""

from __future__ import annotations

import socket
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import app_launcher  # noqa: E402


def test_pick_port_falls_back_when_busy() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.bind(("127.0.0.1", 0))
        busy_port = occupied.getsockname()[1]
        chosen = app_launcher.pick_port("127.0.0.1", busy_port)
        assert chosen != busy_port
        assert chosen > 0


def test_parse_args_defaults() -> None:
    args = app_launcher.parse_args([])
    assert args.host == "127.0.0.1"
    assert args.port == 8000
    assert args.engine == "auto"
    assert args.smoke_test is False


def test_app_launcher_smoke_test_qt_webview() -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT_DIR / "app_launcher.py"), "--smoke-test", "--port", "8765"],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    assert "mounted" in proc.stdout and "True" in proc.stdout
