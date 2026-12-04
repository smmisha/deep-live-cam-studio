"""Standalone desktop app-window launcher for Deep-Live-Cam Web Studio.

Starts the FastAPI backend (`backend.app.main:app`) on localhost and opens it
inside an isolated desktop window without browser tabs (using PySide6
QtWebEngineWidgets with an Edge/Chrome `--app=` fallback). Shuts down the
backend cleanly when the window is closed.
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

ROOT_DIR = Path(__file__).resolve().parent
DLC_DIR = ROOT_DIR / "Deep-Live-Cam"
DEFAULT_ICON = ROOT_DIR / "icon.ico"

# Force GPU rendering & prevent Chromium background throttling on Windows WebEngine
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    "--disable-background-timer-throttling --disable-renderer-backgrounding "
    "--disable-features=CalculateNativeWinOcclusion",
)


def _ensure_paths() -> None:
    for p in (str(ROOT_DIR), str(DLC_DIR)):
        if p not in sys.path:
            sys.path.insert(0, p)


def pick_port(host: str, preferred_port: int) -> int:
    """Return `preferred_port` if free, otherwise an available ephemeral port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, preferred_port))
            return preferred_port
        except OSError:
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def wait_for_server(
    url: str,
    timeout_seconds: float = 20.0,
    thread: Optional[threading.Thread] = None,
) -> bool:
    """Poll `url` until HTTP 200 is returned or timeout/thread termination occurs."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if thread is not None and not thread.is_alive():
            return False
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            time.sleep(0.08)
    return False


class _BackendServer:
    """Lifecycle wrapper around an in-process uvicorn server."""

    def __init__(self, host: str, port: int) -> None:
        _ensure_paths()
        import uvicorn

        config = uvicorn.Config(
            "backend.app.main:app",
            host=host,
            port=port,
            log_level="warning",
            access_log=False,
        )
        self.server = uvicorn.Server(config)
        # Prevent uvicorn from installing its own signal handlers inside a worker thread
        self.server.install_signal_handlers = lambda: None
        self.thread = threading.Thread(
            target=self.server.run,
            name="dlc-studio-uvicorn",
            daemon=True,
        )

    def start(self, host: str, port: int, timeout: float = 25.0) -> None:
        self.thread.start()
        health_url = f"http://{host}:{port}/api/health"
        if not wait_for_server(health_url, timeout_seconds=timeout, thread=self.thread):
            self.stop()
            raise RuntimeError(
                f"Backend server failed to respond on {health_url} within {timeout}s."
            )

    def stop(self) -> None:
        self.server.should_exit = True
        if self.thread.is_alive():
            self.thread.join(timeout=5.0)


def _find_chromium_app_browser() -> Optional[Path]:
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Microsoft"
        / "Edge"
        / "Application"
        / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Microsoft"
        / "Edge"
        / "Application"
        / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
        Path(os.environ.get("LocalAppData", ""))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _run_qt_webview(url: str, icon_path: Path, smoke_test: bool) -> int:
    from PySide6.QtCore import QTimer, QUrl
    from PySide6.QtGui import QColor, QIcon
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication, QMainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("Deep-Live-Cam Studio")
    app.setOrganizationName("Deep-Live-Cam")
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    class StudioPage(QWebEnginePage):
        def __init__(self, profile: QWebEngineProfile, parent=None) -> None:
            super().__init__(profile, parent)
            self.featurePermissionRequested.connect(self._on_permission)

        def _on_permission(self, origin: QUrl, feature: QWebEnginePage.Feature) -> None:
            allowed_hosts = {"127.0.0.1", "localhost"}
            if origin.host() in allowed_hosts and feature in {
                QWebEnginePage.Feature.MediaVideoCapture,
                QWebEnginePage.Feature.MediaAudioCapture,
                QWebEnginePage.Feature.MediaAudioVideoCapture,
                QWebEnginePage.Feature.DesktopVideoCapture,
            }:
                self.setFeaturePermission(
                    origin, feature, QWebEnginePage.PermissionPolicy.PermissionGrantedByUser
                )
            else:
                self.setFeaturePermission(
                    origin, feature, QWebEnginePage.PermissionPolicy.PermissionDeniedByUser
                )

    profile = QWebEngineProfile("DeepLiveCamStudio", app)
    profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.NoCache)
    data_dir = (
        Path(os.environ.get("LOCALAPPDATA", str(ROOT_DIR))) / "DeepLiveCamStudio" / "webview"
    )
    data_dir.mkdir(parents=True, exist_ok=True)
    profile.setPersistentStoragePath(str(data_dir))

    window = QMainWindow()
    window.setWindowTitle("Deep-Live-Cam Studio")
    window.resize(1360, 860)
    window.setMinimumSize(960, 640)
    if icon_path.is_file():
        window.setWindowIcon(QIcon(str(icon_path)))

    if sys.platform == "win32" and not smoke_test:
        try:
            import ctypes

            hwnd = int(window.winId())
            dwmapi = ctypes.windll.dwmapi
            dark = ctypes.c_int(1)
            # DWMWA_USE_IMMERSIVE_DARK_MODE (Win 10 20H1+ / Win 11)
            dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        except Exception:
            pass

    view = QWebEngineView(window)
    page = StudioPage(profile, view)
    page.setBackgroundColor(QColor("#0e0f13"))
    settings = page.settings()
    settings.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
    settings.setAttribute(QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False)
    view.setPage(page)
    window.setCentralWidget(view)

    smoke_result = {"ok": False}

    if smoke_test:
        def on_loaded(ok: bool) -> None:
            if not ok:
                app.exit(2)
                return

            attempts = {"n": 0}

            def check_dom() -> None:
                attempts["n"] += 1

                def on_js(res) -> None:
                    import json

                    payload = res
                    if isinstance(res, str):
                        try:
                            payload = json.loads(res)
                        except json.JSONDecodeError:
                            payload = {}
                    ok_val = (
                        bool(payload.get("mounted"))
                        if isinstance(payload, dict)
                        else bool(payload)
                    )
                    if ok_val or attempts["n"] >= 8:
                        smoke_result["ok"] = ok_val
                        print(f"[DLC.APP] Smoke check result={payload} url={url}", flush=True)
                        app.exit(0 if ok_val else 3)
                    else:
                        QTimer.singleShot(250, check_dom)

                page.runJavaScript(
                    "JSON.stringify({mounted: Boolean(document.querySelector('#root') && document.querySelector('#root').children.length > 0), title: document.title})",
                    on_js,
                )

            QTimer.singleShot(250, check_dom)

        view.loadFinished.connect(on_loaded)
        QTimer.singleShot(15000, lambda: app.exit(4))

    view.setUrl(QUrl(url))
    if not smoke_test:
        window.show()

    rc = app.exec()
    if smoke_test and not smoke_result["ok"] and rc == 0:
        return 3
    return rc


def _run_chromium_app(url: str) -> int:
    browser = _find_chromium_app_browser()
    if browser is None:
        import webbrowser

        webbrowser.open(url)
        return 0

    profile_dir = Path(tempfile.mkdtemp(prefix="dlc_studio_app_"))
    try:
        proc = subprocess.Popen(
            [
                str(browser),
                f"--app={url}",
                f"--user-data-dir={profile_dir}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-features=CalculateNativeWinOcclusion",
            ]
        )
        return proc.wait()
    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Launch Deep-Live-Cam Web Studio inside an isolated desktop app window."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Preferred port (default: 8000)")
    parser.add_argument(
        "--engine",
        choices=("auto", "qt", "browser-app"),
        default="auto",
        help="Window host backend (default: auto)",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Headless/offscreen smoke verification: boot backend, load Web Studio UI, exit 0/non-zero.",
    )
    parser.add_argument("--icon", default=str(DEFAULT_ICON), help="Window icon path")
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    if args.smoke_test:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    port = pick_port(args.host, args.port)
    url = f"http://{args.host}:{port}"
    server = _BackendServer(args.host, port)
    server.start(args.host, port)

    try:
        if args.engine == "browser-app":
            return _run_chromium_app(url)

        try:
            return _run_qt_webview(url, Path(args.icon), smoke_test=args.smoke_test)
        except ImportError:
            if args.engine == "qt" or args.smoke_test:
                raise
            return _run_chromium_app(url)
    finally:
        server.stop()


if __name__ == "__main__":
    raise SystemExit(main())
