"""End-to-end browser verification of the built frontend served by FastAPI."""

from __future__ import annotations

import subprocess
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE_DIR = Path(__file__).resolve().parent.parent.parent
VENV_PYTHON = BASE_DIR / "Deep-Live-Cam" / "venv" / "Scripts" / "python.exe"
FIXTURES = BASE_DIR / "Deep-Live-Cam" / "tests" / "fixtures"
EVIDENCE_DIR = BASE_DIR / ".harness" / "evidence"
PORT = 8765
URL = f"http://127.0.0.1:{PORT}"


def wait_for_server(timeout_sec: float = 30.0) -> None:
    deadline = time.time() + timeout_sec
    last_err = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{URL}/api/health", timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception as exc:
            last_err = exc
        time.sleep(0.4)
    raise RuntimeError(f"Server did not become ready in {timeout_sec}s: {last_err}")


def main() -> int:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    log_path = EVIDENCE_DIR / "e2e_server.log"
    log_file = log_path.open("w", encoding="utf-8")
    server = subprocess.Popen(
        [
            str(VENV_PYTHON),
            "-m",
            "uvicorn",
            "backend.app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(PORT),
        ],
        cwd=str(BASE_DIR),
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    try:
        wait_for_server(35.0)
        print("Server is up at", URL)

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            console_errors = []
            page_errors = []
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text)
                if msg.type == "error"
                else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            try:
                page.goto(URL, wait_until="networkidle")
                page.wait_for_selector("text=CUDA (NVIDIA)", timeout=15000)

                file_inputs = page.locator("input[type='file']")
                assert file_inputs.count() >= 2, f"Expected >=2 file inputs, got {file_inputs.count()}"
                file_inputs.nth(0).set_input_files(str(FIXTURES / "face_b.jpg"))
                page.wait_for_selector("text=face_b.jpg", timeout=10000)
                file_inputs.nth(1).set_input_files(str(FIXTURES / "face_a.jpg"))
                page.wait_for_selector("text=face_a.jpg", timeout=10000)

                page.get_by_role("button", name="Обновить превью").click()
                page.wait_for_selector("img[alt='Preview frame']", timeout=45000)

                page.get_by_role("button", name="До / После").click()
                page.wait_for_selector(".compare-container", timeout=5000)

                page.get_by_role("button", name="Запустить обработку").click()
                page.wait_for_selector("img[alt='Result']", timeout=45000)
                page.wait_for_selector("text=Скачать результат", timeout=10000)

                desktop_shot = EVIDENCE_DIR / "e2e_studio_desktop.png"
                page.screenshot(path=str(desktop_shot), full_page=True)

                page.get_by_role("button", name="Live Камера").click()
                page.wait_for_selector("text=Камера браузера", timeout=5000)
                live_shot = EVIDENCE_DIR / "e2e_live_desktop.png"
                page.screenshot(path=str(live_shot), full_page=True)

                page.get_by_role("button", name="Система").click()
                page.wait_for_selector("text=inswapper_128.onnx", timeout=5000)
                diag_shot = EVIDENCE_DIR / "e2e_diagnostics_desktop.png"
                page.screenshot(path=str(diag_shot), full_page=True)

                page.set_viewport_size({"width": 390, "height": 844})
                page.get_by_role("button", name="Студия").click()
                page.wait_for_timeout(200)
                overflow = page.evaluate(
                    "document.documentElement.scrollWidth > document.documentElement.clientWidth"
                )
                mobile_shot = EVIDENCE_DIR / "e2e_studio_mobile.png"
                page.screenshot(path=str(mobile_shot), full_page=True)

                assert not overflow, "Horizontal overflow detected at 390px width"
                assert not console_errors, f"Console errors: {console_errors}"
                assert not page_errors, f"Uncaught page errors: {page_errors}"

                print("Playwright E2E PASSED! Zero console/page errors, no overflow.")
                return 0
            except Exception as exc:
                page.screenshot(path=str(EVIDENCE_DIR / "e2e_failure.png"), full_page=True)
                print("FAILURE:", exc)
                print("Console errors:", console_errors)
                print("Page errors:", page_errors)
                raise
            finally:
                browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
        log_file.close()
        print("=== Server Log Tail ===")
        print("\n".join(log_path.read_text(encoding="utf-8", errors="ignore").splitlines()[-25:]))
        # Keep workspace clean after test run
        ws_dir = BASE_DIR / "backend" / ".workspace"
        for sub in ("uploads", "outputs", "temp", "faces"):
            d = ws_dir / sub
            if d.is_dir():
                for child in d.iterdir():
                    if child.is_dir():
                        import shutil
                        shutil.rmtree(child, ignore_errors=True)
                    else:
                        child.unlink(missing_ok=True)
        idx = ws_dir / "media_index.json"
        if idx.is_file():
            idx.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
