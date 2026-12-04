"""Real-time WebSocket endpoint for browser webcam and server camera streaming."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Optional

import anyio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..config import ensure_dlc_imported
from ..engine_adapter import build_processing_params
from ..schemas import ProcessingOptionsSchema
from ..storage import media_storage

ensure_dlc_imported()

from modules import engine  # noqa: E402
from modules.video_capture import VideoCapturer  # noqa: E402

router = APIRouter(prefix="/api", tags=["live"])


class _LiveSessionState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.source_media_id: Optional[str] = None
        self.options = ProcessingOptionsSchema()
        self.processor = engine.LiveFrameProcessor()
        self.preview_hidden: bool = False
        self.server_cam_stop = threading.Event()
        self.server_cam_task: Optional[asyncio.Task] = None

    def get_params(self) -> engine.ProcessingParams:
        with self.lock:
            return build_processing_params(
                storage=media_storage,
                source_media_id=self.source_media_id,
                target_media_id=None,
                output_path=None,
                options=self.options,
            )


def _open_server_camera(camera_index: int) -> Optional[VideoCapturer]:
    com_init = False
    try:
        import comtypes

        comtypes.CoInitialize()
        com_init = True
    except Exception:
        pass
    try:
        cap = VideoCapturer(camera_index)
        if not cap.start(640, 360, 30):
            cap.release()
            return None
        return cap
    finally:
        if com_init:
            try:
                import comtypes

                comtypes.CoUninitialize()
            except Exception:
                pass


@router.websocket("/ws/live")
async def ws_live_stream(websocket: WebSocket) -> None:
    await websocket.accept()
    state = _LiveSessionState()
    frame_counter = 0

    async def stop_server_camera() -> None:
        state.server_cam_stop.set()
        if state.server_cam_task is not None:
            state.server_cam_task.cancel()
            try:
                await state.server_cam_task
            except BaseException:
                pass
            state.server_cam_task = None

    async def run_server_camera(camera_index: int) -> None:
        cap = None
        capture_thread: Optional[threading.Thread] = None
        preview_task: Optional[asyncio.Task] = None
        try:
            cap = await anyio.to_thread.run_sync(_open_server_camera, camera_index)
            if cap is None:
                await websocket.send_json(
                    {"type": "error", "message": f"Failed to start server camera {camera_index}"}
                )
                return

            await websocket.send_json(
                {
                    "type": "status",
                    "server_camera": "running",
                    "width": cap.actual_width,
                    "height": cap.actual_height,
                    "fps": round(cap.actual_fps, 1),
                }
            )

            latest_slot: dict[str, object] = {"frame": None}
            slot_lock = threading.Lock()
            frame_ready = threading.Event()

            def _capture_loop() -> None:
                while not state.server_cam_stop.is_set():
                    ok, raw_frame = cap.read()
                    if not ok or raw_frame is None:
                        time.sleep(0.01)
                        continue
                    with slot_lock:
                        latest_slot["frame"] = raw_frame
                    frame_ready.set()

            capture_thread = threading.Thread(
                target=_capture_loop, name=f"cam-cap-{camera_index}", daemon=True
            )
            capture_thread.start()

            preview_queue: asyncio.Queue = asyncio.Queue(maxsize=1)

            async def _preview_sender() -> None:
                sent_count = 0
                while not state.server_cam_stop.is_set():
                    out_bytes, stats = await preview_queue.get()
                    try:
                        if out_bytes is not None:
                            await asyncio.wait_for(websocket.send_bytes(out_bytes), timeout=0.5)
                        sent_count += 1
                        if sent_count % 5 == 0 or sent_count == 1:
                            await asyncio.wait_for(
                                websocket.send_json({"type": "stats", **stats}),
                                timeout=0.5,
                            )
                    except asyncio.TimeoutError:
                        # Minimized/stalled browser tab must never block virtual camera output
                        continue
                    except Exception:
                        break

            preview_task = asyncio.create_task(_preview_sender())

            def _wait_and_process(encode_preview: bool):
                if not frame_ready.wait(timeout=0.15):
                    return None
                frame_ready.clear()
                with slot_lock:
                    raw = latest_slot["frame"]
                    latest_slot["frame"] = None
                if raw is None:
                    return None
                params = state.get_params()
                return state.processor.process_bgr(raw, params, encode_jpeg=encode_preview)

            counter = 0
            while not state.server_cam_stop.is_set():
                encode_preview = not state.preview_hidden
                res = await anyio.to_thread.run_sync(_wait_and_process, encode_preview)
                if res is None:
                    await asyncio.sleep(0.005)
                    continue
                out_bytes, stats = res
                counter += 1
                if out_bytes is not None or counter % 5 == 0 or counter == 1:
                    if preview_queue.full():
                        try:
                            preview_queue.get_nowait()
                        except asyncio.QueueEmpty:
                            pass
                    try:
                        preview_queue.put_nowait((out_bytes, stats))
                    except asyncio.QueueFull:
                        pass
                await asyncio.sleep(0.001)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            try:
                await websocket.send_json({"type": "error", "message": str(exc)})
            except Exception:
                pass
        finally:
            state.server_cam_stop.set()
            if preview_task is not None:
                preview_task.cancel()
                try:
                    await preview_task
                except BaseException:
                    pass
            if capture_thread is not None and capture_thread.is_alive():
                capture_thread.join(timeout=0.5)
            if cap is not None:
                await anyio.to_thread.run_sync(cap.release)

    try:
        while True:
            msg = await websocket.receive()
            if msg["type"] == "websocket.disconnect":
                break

            if msg.get("text") is not None:
                try:
                    data = json.loads(msg["text"])
                except json.JSONDecodeError:
                    await websocket.send_json({"type": "error", "message": "Invalid JSON message"})
                    continue

                msg_type = data.get("type")
                if msg_type == "config":
                    try:
                        opts_raw = data.get("options") or {}
                        new_opts = ProcessingOptionsSchema(**opts_raw)
                        src_id = data.get("source_media_id")
                        if src_id:
                            media_storage.get(src_id)
                        with state.lock:
                            state.source_media_id = src_id
                            state.options = new_opts
                        await websocket.send_json({"type": "ack", "source_media_id": src_id})
                    except Exception as exc:
                        await websocket.send_json({"type": "error", "message": str(exc)})

                elif msg_type == "visibility":
                    state.preview_hidden = bool(data.get("hidden", False))
                elif msg_type == "server_camera":
                    action = data.get("action")
                    if action == "start":
                        await stop_server_camera()
                        state.server_cam_stop.clear()
                        cam_idx = int(data.get("camera_index", 0))
                        state.server_cam_task = asyncio.create_task(run_server_camera(cam_idx))
                    elif action == "stop":
                        await stop_server_camera()
                        await websocket.send_json({"type": "status", "server_camera": "stopped"})
                continue

            raw_bytes = msg.get("bytes")
            if raw_bytes:
                try:
                    params = state.get_params()
                    out_bytes, stats = await anyio.to_thread.run_sync(
                        state.processor.process_jpeg, raw_bytes, params
                    )
                    await websocket.send_bytes(out_bytes)
                    frame_counter += 1
                    if frame_counter % 5 == 0 or frame_counter == 1:
                        await websocket.send_json({"type": "stats", **stats})
                except Exception as exc:
                    await websocket.send_json({"type": "error", "message": str(exc)})
    except WebSocketDisconnect:
        pass
    finally:
        await stop_server_camera()
        await anyio.to_thread.run_sync(state.processor.close)
