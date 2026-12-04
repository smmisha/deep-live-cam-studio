import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.app.main import app
from backend.app.storage import media_storage

FIXTURES_DIR = BASE_DIR / "Deep-Live-Cam" / "tests" / "fixtures"
FACE_A = FIXTURES_DIR / "face_a.jpg"
FACE_B = FIXTURES_DIR / "face_b.jpg"
MULTI_FACES = FIXTURES_DIR / "multi_faces.jpg"
SAMPLE_VIDEO_AUDIO = FIXTURES_DIR / "sample_video_audio.mp4"


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as tc:
        yield tc


def _upload(client: TestClient, path: Path, role: str) -> dict:
    with path.open("rb") as f:
        resp = client.post(
            "/api/media/upload",
            data={"role": role},
            files={"file": (path.name, f, "application/octet-stream")},
        )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_health_and_cameras(client: TestClient):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["ffmpeg_available"] is True
    assert data["insightface_buffalo_l"] is True
    assert data["models"]["inswapper_128.onnx"]["present"] is True
    assert "virtual_camera" in data

    cam_resp = client.get("/api/cameras")
    assert cam_resp.status_code == 200
    assert "cameras" in cam_resp.json()


def test_media_upload_validation_and_crud(client: TestClient):
    bad = client.post(
        "/api/media/upload",
        data={"role": "source"},
        files={"file": ("video.mp4", b"1234", "video/mp4")},
    )
    assert bad.status_code == 400

    empty = client.post(
        "/api/media/upload",
        data={"role": "target"},
        files={"file": ("empty.jpg", b"", "image/jpeg")},
    )
    assert empty.status_code == 400

    uploaded = _upload(client, FACE_A, "source")
    mid = uploaded["media_id"]
    try:
        assert uploaded["kind"] == "image"
        assert uploaded["width"] == 1280 and uploaded["height"] == 720

        file_resp = client.get(uploaded["file_url"])
        assert file_resp.status_code == 200
        assert len(file_resp.content) == uploaded["size_bytes"]

        thumb_resp = client.get(uploaded["thumbnail_url"])
        assert thumb_resp.status_code == 200
        assert len(thumb_resp.content) > 1000
    finally:
        del_resp = client.delete(f"/api/media/{mid}")
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True


def test_detect_faces_and_preview_image_and_video(client: TestClient):
    src = _upload(client, FACE_B, "source")
    tgt_multi = _upload(client, MULTI_FACES, "target")
    tgt_vid = _upload(client, SAMPLE_VIDEO_AUDIO, "target")
    try:
        # Detect faces on multi-face image
        det_resp = client.post(
            "/api/faces/detect",
            json={"media_id": tgt_multi["media_id"]},
        )
        assert det_resp.status_code == 200, det_resp.text
        faces = det_resp.json()["faces"]
        assert len(faces) >= 2

        thumb_resp = client.get(faces[0]["thumbnail_url"])
        assert thumb_resp.status_code == 200 and len(thumb_resp.content) > 500

        # Render preview on image with GPEN256 + mouth mask
        prev_img = client.post(
            "/api/preview",
            json={
                "source_media_id": src["media_id"],
                "target_media_id": tgt_multi["media_id"],
                "frame_number": 0,
                "options": {
                    "enhancer": "gpen256",
                    "many_faces": True,
                    "mouth_mask": True,
                    "mouth_mask_size": 35.0,
                    "opacity": 0.9,
                },
            },
        )
        assert prev_img.status_code == 200, prev_img.text
        assert prev_img.headers["content-type"].startswith("image/jpeg")
        assert int(prev_img.headers["x-frame-width"]) == 1280

        # Render preview on video at frame 2
        prev_vid = client.post(
            "/api/preview",
            json={
                "source_media_id": src["media_id"],
                "target_media_id": tgt_vid["media_id"],
                "frame_number": 2,
                "options": {"enhancer": "none", "poisson_blend": True},
            },
        )
        assert prev_vid.status_code == 200, prev_vid.text
        assert int(prev_vid.headers["x-total-frames"]) >= 8
    finally:
        client.delete(f"/api/media/{src['media_id']}")
        client.delete(f"/api/media/{tgt_multi['media_id']}")
        client.delete(f"/api/media/{tgt_vid['media_id']}")


def test_async_jobs_image_video_and_websocket(client: TestClient, tmp_path: Path):
    src_a = _upload(client, FACE_A, "source")
    src_b = _upload(client, FACE_B, "source")
    tgt_multi = _upload(client, MULTI_FACES, "target")
    tgt_vid = _upload(client, SAMPLE_VIDEO_AUDIO, "target")

    try:
        # 1. Image job with face mapping
        det = client.post("/api/faces/detect", json={"media_id": tgt_multi["media_id"]})
        assert det.status_code == 200
        job_img_resp = client.post(
            "/api/jobs",
            json={
                "target_media_id": tgt_multi["media_id"],
                "options": {
                    "map_faces": True,
                    "face_mappings": [
                        {"target_id": 0, "source_media_id": src_a["media_id"]},
                        {"target_id": 1, "source_media_id": src_b["media_id"]},
                    ],
                },
            },
        )
        assert job_img_resp.status_code == 202, job_img_resp.text
        img_job_id = job_img_resp.json()["job_id"]

        with client.websocket_connect(f"/api/ws/jobs/{img_job_id}") as ws:
            final_msg = None
            while True:
                msg = ws.receive_json()
                final_msg = msg
                if msg["status"] in ("completed", "failed", "cancelled"):
                    break
            assert final_msg["status"] == "completed", final_msg

        img_dl = client.get(final_msg["result_url"])
        assert img_dl.status_code == 200
        decoded = cv2.imdecode(np.frombuffer(img_dl.content, dtype=np.uint8), cv2.IMREAD_COLOR)
        assert decoded is not None and decoded.shape == (720, 1280, 3)

        # 2. Video job with audio preservation and WebSocket progress
        job_vid_resp = client.post(
            "/api/jobs",
            json={
                "source_media_id": src_b["media_id"],
                "target_media_id": tgt_vid["media_id"],
                "options": {
                    "keep_fps": True,
                    "keep_audio": True,
                    "enhancer": "none",
                },
            },
        )
        assert job_vid_resp.status_code == 202, job_vid_resp.text
        vid_job_id = job_vid_resp.json()["job_id"]

        statuses = []
        with client.websocket_connect(f"/api/ws/jobs/{vid_job_id}") as ws:
            final_vid = None
            while True:
                msg = ws.receive_json()
                statuses.append(msg["status"])
                final_vid = msg
                if msg["status"] in ("completed", "failed", "cancelled"):
                    break
            assert final_vid["status"] == "completed", final_vid

        vid_dl = client.get(final_vid["result_url"])
        assert vid_dl.status_code == 200 and len(vid_dl.content) > 5000
        out_vid = tmp_path / "downloaded.mp4"
        out_vid.write_bytes(vid_dl.content)

        # Verify output video keeps audio stream
        from modules.utilities import has_audio_stream

        assert has_audio_stream(str(out_vid)) is True
    finally:
        client.delete(f"/api/media/{src_a['media_id']}")
        client.delete(f"/api/media/{src_b['media_id']}")
        client.delete(f"/api/media/{tgt_multi['media_id']}")
        client.delete(f"/api/media/{tgt_vid['media_id']}")


def test_job_cancel_endpoint(client: TestClient):
    src = _upload(client, FACE_B, "source")
    tgt_vid = _upload(client, SAMPLE_VIDEO_AUDIO, "target")
    try:
        resp = client.post(
            "/api/jobs",
            json={
                "source_media_id": src["media_id"],
                "target_media_id": tgt_vid["media_id"],
                "options": {"enhancer": "none"},
            },
        )
        assert resp.status_code == 202
        job_id = resp.json()["job_id"]
        cancel_resp = client.post(f"/api/jobs/{job_id}/cancel")
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["job_id"] == job_id

        with client.websocket_connect(f"/api/ws/jobs/{job_id}") as ws:
            final = None
            while True:
                msg = ws.receive_json()
                final = msg
                if msg["status"] in ("completed", "failed", "cancelled"):
                    break
            assert final["status"] in ("cancelled", "completed")
    finally:
        client.delete(f"/api/media/{src['media_id']}")
        client.delete(f"/api/media/{tgt_vid['media_id']}")


def test_live_websocket_frame_processing(client: TestClient):
    src = _upload(client, FACE_B, "source")
    frame_bytes = FACE_A.read_bytes()
    try:
        with client.websocket_connect("/api/ws/live") as ws:
            ws.send_text(
                json.dumps(
                    {
                        "type": "config",
                        "source_media_id": src["media_id"],
                        "options": {
                            "enhancer": "none",
                            "live_mirror": True,
                            "show_fps": True,
                            "mouth_mask": True,
                            "mouth_mask_size": 25.0,
                        },
                    }
                )
            )
            ack = ws.receive_json()
            assert ack["type"] == "ack"

            ws.send_text(json.dumps({"type": "visibility", "hidden": True}))
            ws.send_bytes(frame_bytes)
            out_bytes = ws.receive_bytes()
            assert len(out_bytes) > 5000
            decoded = cv2.imdecode(np.frombuffer(out_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
            assert decoded is not None and decoded.shape == (720, 1280, 3)

            stats = ws.receive_json()
            assert stats["type"] == "stats"
            assert stats["latency_ms"] > 0
            assert stats["source_face_detected"] is True
            assert stats["target_faces"] >= 1
    finally:
        client.delete(f"/api/media/{src['media_id']}")


def test_corrupt_upload_and_random_face_endpoint(client: TestClient, monkeypatch):
    from backend.app.config import UPLOADS_DIR
    import backend.app.routers.media as media_router

    before_uploads = set(p.name for p in UPLOADS_DIR.iterdir()) if UPLOADS_DIR.is_dir() else set()
    corrupt = client.post(
        "/api/media/upload",
        data={"role": "source"},
        files={"file": ("not_image.jpg", b"<!DOCTYPE html><html>err</html>", "image/jpeg")},
    )
    assert corrupt.status_code == 400
    detail = corrupt.json()["detail"]
    assert "Unable to read image" in detail
    assert "not_image.jpg" in detail
    after_uploads = set(p.name for p in UPLOADS_DIR.iterdir()) if UPLOADS_DIR.is_dir() else set()
    assert after_uploads == before_uploads

    sample_bytes = FACE_A.read_bytes()
    monkeypatch.setattr(media_router, "fetch_random_face_bytes", lambda timeout=10: sample_bytes)
    rnd = client.post("/api/media/random-face")
    assert rnd.status_code == 200, rnd.text
    rnd_data = rnd.json()
    try:
        assert rnd_data["role"] == "source"
        assert rnd_data["width"] == 1280 and rnd_data["height"] == 720
        assert client.get(rnd_data["thumbnail_url"]).status_code == 200
    finally:
        client.delete(f"/api/media/{rnd_data['media_id']}")

    def _fail_random(timeout=10):
        raise ValueError("remote returned HTML")

    monkeypatch.setattr(media_router, "fetch_random_face_bytes", _fail_random)
    bad_rnd = client.post("/api/media/random-face")
    assert bad_rnd.status_code == 502
