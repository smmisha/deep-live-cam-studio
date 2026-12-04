import os
import shutil
import threading
from pathlib import Path
from typing import Any

import cv2
import insightface
from tqdm import tqdm

import modules.globals
from modules import imread_unicode, imwrite_unicode
from modules.cluster_analysis import find_closest_centroid, find_cluster_centroids
from modules.typing import Frame
from modules.utilities import (
    clean_temp,
    create_temp,
    extract_frames,
    get_temp_directory_path,
    get_temp_frame_paths,
)

FACE_ANALYSER = None
FACE_ANALYSER_LOCK = threading.Lock()

DET_SIZE = (640, 640)


def _safe_crop(frame: Frame, bbox: Any) -> Any:
    """Safely slice a bounding box clamped to frame dimensions."""
    if frame is None or bbox is None:
        return None
    h, w = frame.shape[:2]
    x1 = max(0, min(w, int(bbox[0])))
    y1 = max(0, min(h, int(bbox[1])))
    x2 = max(0, min(w, int(bbox[2])))
    y2 = max(0, min(h, int(bbox[3])))
    if x2 <= x1 or y2 <= y1:
        return None
    crop = frame[y1:y2, x1:x2]
    return crop if crop.size > 0 else None


def get_face_analyser() -> Any:
    """Get face analyser with thread-safe initialization."""
    global FACE_ANALYSER

    if FACE_ANALYSER is None:
        with FACE_ANALYSER_LOCK:
            if FACE_ANALYSER is None:
                from modules.model_downloader import ensure_insightface_pack
                from modules.processors.frame._onnx_enhancer import (
                    build_provider_config,
                )
                from modules.runtime_env import configure_accelerator_runtime

                configure_accelerator_runtime()
                ensure_insightface_pack("buffalo_l")
                providers = build_provider_config()
                FACE_ANALYSER = insightface.app.FaceAnalysis(
                    name="buffalo_l",
                    providers=providers,
                    allowed_modules=["detection", "recognition", "landmark_2d_106"],
                )
                FACE_ANALYSER.prepare(ctx_id=0, det_size=DET_SIZE)
                _optimize_det_model(FACE_ANALYSER, providers)
    return FACE_ANALYSER


def _optimize_det_model(fa: Any, providers) -> None:
    """Replace the detection model's ONNX session with a CoreML-optimized one."""
    from modules.onnx_optimize import IS_APPLE_SILICON, optimize_for_coreml

    if not IS_APPLE_SILICON:
        return

    det_model = fa.det_model
    model_path = getattr(det_model, "model_file", None)
    if model_path is None or not os.path.exists(model_path):
        return

    input_shape = (1, 3, DET_SIZE[1], DET_SIZE[0])
    optimized_path = optimize_for_coreml(model_path, input_shape=input_shape)
    if optimized_path == model_path:
        return

    import onnxruntime

    session_options = onnxruntime.SessionOptions()
    session_options.graph_optimization_level = (
        onnxruntime.GraphOptimizationLevel.ORT_ENABLE_ALL
    )

    det_providers = []
    for p in providers:
        name = p[0] if isinstance(p, tuple) else p
        if name == "CoreMLExecutionProvider":
            det_providers.append(
                (
                    "CoreMLExecutionProvider",
                    {"ModelFormat": "MLProgram", "MLComputeUnits": "CPUAndGPU"},
                )
            )
        else:
            det_providers.append(p)

    det_model.session = onnxruntime.InferenceSession(
        optimized_path,
        sess_options=session_options,
        providers=det_providers,
    )


def _needs_landmark() -> bool:
    """Check whether any active feature requires 106-point landmarks."""
    if getattr(modules.globals, "mouth_mask", False):
        return True
    processors = getattr(modules.globals, "frame_processors", [])
    return any(
        p in processors
        for p in ("face_enhancer", "face_enhancer_gpen256", "face_enhancer_gpen512")
    )


def _is_dml() -> bool:
    return any("DmlExecutionProvider" in str(p) for p in modules.globals.execution_providers)


def _detect_with_padding(fa: Any, frame: Frame) -> tuple:
    """Run SCRFD detection with a padded retry for tightly cropped close-ups."""
    bboxes, kpss = fa.det_model.detect(frame, max_num=0, metric="default")
    if bboxes.shape[0] > 0 or frame is None:
        return bboxes, kpss

    h, w = frame.shape[:2]
    if h <= 0 or w <= 0:
        return bboxes, kpss

    pad_y = max(64, h // 2)
    pad_x = max(64, w // 2)
    padded = cv2.copyMakeBorder(
        frame,
        pad_y,
        pad_y,
        pad_x,
        pad_x,
        cv2.BORDER_CONSTANT,
        value=(114, 114, 114),
    )
    bboxes_p, kpss_p = fa.det_model.detect(padded, max_num=0, metric="default")
    if bboxes_p.shape[0] == 0:
        return bboxes, kpss

    bboxes_adj = bboxes_p.copy()
    bboxes_adj[:, [0, 2]] = (bboxes_adj[:, [0, 2]] - pad_x).clip(0, w)
    bboxes_adj[:, [1, 3]] = (bboxes_adj[:, [1, 3]] - pad_y).clip(0, h)
    if kpss_p is not None:
        kpss_adj = kpss_p.copy()
        kpss_adj[:, :, 0] -= pad_x
        kpss_adj[:, :, 1] -= pad_y
    else:
        kpss_adj = None
    return bboxes_adj, kpss_adj


def _analyse_faces(frame: Frame) -> list:
    """Run face detection, then recognition (and optionally landmark)."""
    fa = get_face_analyser()

    bboxes, kpss = _detect_with_padding(fa, frame)
    if bboxes.shape[0] == 0:
        return []

    need_landmark = _needs_landmark()
    rec_model = fa.models.get("recognition")
    lmk_model = fa.models.get("landmark_2d_106") if need_landmark else None

    from insightface.app.common import Face

    faces = []
    for i in range(bboxes.shape[0]):
        face = Face(
            bbox=bboxes[i, 0:4],
            kps=kpss[i] if kpss is not None else None,
            det_score=bboxes[i, 4],
        )
        if rec_model is not None:
            rec_model.get(frame, face)
        if lmk_model is not None:
            lmk_model.get(frame, face)
        faces.append(face)

    return faces


def get_one_face(frame: Frame, faces: Any = None) -> Any:
    if frame is None and faces is None:
        return None
    if faces is None:
        if _is_dml():
            with modules.globals.dml_lock:
                faces = _analyse_faces(frame)
        else:
            faces = _analyse_faces(frame)
    try:
        return min(faces, key=lambda x: x.bbox[0])
    except (ValueError, TypeError):
        return None


def get_many_faces(frame: Frame) -> Any:
    if frame is None:
        return None
    try:
        if _is_dml():
            with modules.globals.dml_lock:
                return _analyse_faces(frame)
        else:
            return _analyse_faces(frame)
    except IndexError:
        return None


def detect_one_face_fast(frame: Frame) -> Any:
    """Detection-only — skips landmark and recognition models."""
    if frame is None:
        return None
    from insightface.app.common import Face

    fa = get_face_analyser()
    if _is_dml():
        with modules.globals.dml_lock:
            bboxes, kpss = _detect_with_padding(fa, frame)
    else:
        bboxes, kpss = _detect_with_padding(fa, frame)
    if bboxes.shape[0] == 0:
        return None
    idx = int(bboxes[:, 0].argmin())
    return Face(bbox=bboxes[idx, :4], kps=kpss[idx], det_score=bboxes[idx, 4])


def detect_many_faces_fast(frame: Frame) -> Any:
    """Detection-only multi-face — skips landmark and recognition."""
    if frame is None:
        return None
    from insightface.app.common import Face

    fa = get_face_analyser()
    if _is_dml():
        with modules.globals.dml_lock:
            bboxes, kpss = _detect_with_padding(fa, frame)
    else:
        bboxes, kpss = _detect_with_padding(fa, frame)
    if bboxes.shape[0] == 0:
        return None
    return [
        Face(bbox=bboxes[i, :4], kps=kpss[i], det_score=bboxes[i, 4])
        for i in range(bboxes.shape[0])
    ]


def ensure_landmarks(frame: Frame, faces: Any) -> None:
    """Run the 2d106 landmark model in-place on faces that lack it."""
    if frame is None or faces is None:
        return
    if not isinstance(faces, (list, tuple)):
        faces = [faces]

    fa = get_face_analyser()
    lmk_model = fa.models.get("landmark_2d_106")
    if lmk_model is None:
        return

    for face in faces:
        if face is None:
            continue
        if getattr(face, "landmark_2d_106", None) is None:
            try:
                if _is_dml():
                    with modules.globals.dml_lock:
                        lmk_model.get(frame, face)
                else:
                    lmk_model.get(frame, face)
            except Exception as e:  # pragma: no cover - never break the swap
                print(f"Error computing 2d106 landmarks: {e}")


def has_valid_map() -> bool:
    for item in modules.globals.source_target_map:
        if "source" in item and "target" in item:
            return True
    return False


def default_source_face() -> Any:
    for item in modules.globals.source_target_map:
        if "source" in item:
            return item["source"]["face"]
    return None


def simplify_maps() -> Any:
    centroids = []
    faces = []
    for item in modules.globals.source_target_map:
        if "source" in item and "target" in item:
            centroids.append(item["target"]["face"].normed_embedding)
            faces.append(item["source"]["face"])

    modules.globals.simple_map = {"source_faces": faces, "target_embeddings": centroids}
    return None


def add_blank_map() -> Any:
    try:
        max_id = -1
        if len(modules.globals.source_target_map) > 0:
            max_id = max(modules.globals.source_target_map, key=lambda x: x["id"])["id"]

        modules.globals.source_target_map.append({"id": max_id + 1})
    except ValueError:
        return None


def get_unique_faces_from_target_image() -> Any:
    try:
        modules.globals.source_target_map = []
        target_frame = imread_unicode(modules.globals.target_path)
        if target_frame is None:
            return None
        many_faces = get_many_faces(target_frame)
        if not many_faces:
            return None

        idx = 0
        for face in many_faces:
            crop = _safe_crop(target_frame, face["bbox"])
            if crop is None:
                continue
            modules.globals.source_target_map.append(
                {
                    "id": idx,
                    "target": {
                        "cv2": crop,
                        "face": face,
                    },
                }
            )
            idx += 1
        return modules.globals.source_target_map or None
    except ValueError:
        return None


def get_unique_faces_from_target_video() -> Any:
    try:
        modules.globals.source_target_map = []
        frame_face_embeddings = []
        face_embeddings = []

        print("Creating temp resources...")
        clean_temp(modules.globals.target_path)
        create_temp(modules.globals.target_path)
        print("Extracting frames...")
        extract_frames(modules.globals.target_path)

        temp_frame_paths = get_temp_frame_paths(modules.globals.target_path)
        if not temp_frame_paths:
            clean_temp(modules.globals.target_path)
            return None

        frame_idx = 0
        for temp_frame_path in tqdm(temp_frame_paths, desc="Extracting face embeddings from frames"):
            temp_frame = imread_unicode(temp_frame_path)
            if temp_frame is None:
                continue
            many_faces = get_many_faces(temp_frame)
            if not many_faces:
                continue

            for face in many_faces:
                if getattr(face, "normed_embedding", None) is not None:
                    face_embeddings.append(face.normed_embedding)

            frame_face_embeddings.append(
                {"frame": frame_idx, "faces": many_faces, "location": temp_frame_path}
            )
            frame_idx += 1

        if not face_embeddings:
            clean_temp(modules.globals.target_path)
            return None

        centroids = find_cluster_centroids(face_embeddings)

        for frame in frame_face_embeddings:
            for face in frame["faces"]:
                closest_centroid_index, _ = find_closest_centroid(centroids, face.normed_embedding)
                if closest_centroid_index >= 0:
                    face["target_centroid"] = closest_centroid_index

        for i in range(len(centroids)):
            modules.globals.source_target_map.append({"id": i})

            temp = []
            for frame in tqdm(frame_face_embeddings, desc=f"Mapping frame embeddings to centroids-{i}"):
                temp.append(
                    {
                        "frame": frame["frame"],
                        "faces": [face for face in frame["faces"] if face.get("target_centroid") == i],
                        "location": frame["location"],
                    }
                )

            modules.globals.source_target_map[i]["target_faces_in_frame"] = temp

        default_target_face()
        return modules.globals.source_target_map or None
    except Exception:
        clean_temp(modules.globals.target_path)
        return None


def default_target_face():
    for item in modules.globals.source_target_map:
        best_face = None
        best_frame = None
        for frame in item.get("target_faces_in_frame", []):
            if len(frame["faces"]) > 0:
                best_face = frame["faces"][0]
                best_frame = frame
                break

        if best_face is None or best_frame is None:
            continue

        for frame in item.get("target_faces_in_frame", []):
            for face in frame["faces"]:
                if face["det_score"] > best_face["det_score"]:
                    best_face = face
                    best_frame = frame

        target_frame = imread_unicode(best_frame["location"])
        crop = _safe_crop(target_frame, best_face["bbox"])
        if crop is not None:
            item["target"] = {
                "cv2": crop,
                "face": best_face,
            }


def dump_faces(centroids: Any, frame_face_embeddings: list):
    temp_directory_path = get_temp_directory_path(modules.globals.target_path)

    for i in range(len(centroids)):
        cluster_dir = os.path.join(temp_directory_path, str(i))
        if os.path.exists(cluster_dir) and os.path.isdir(cluster_dir):
            shutil.rmtree(cluster_dir)
        Path(cluster_dir).mkdir(parents=True, exist_ok=True)

        for frame in tqdm(frame_face_embeddings, desc=f"Copying faces to temp/./{i}"):
            temp_frame = imread_unicode(frame["location"])
            if temp_frame is None:
                continue

            for j, face in enumerate(frame["faces"]):
                if face.get("target_centroid") == i:
                    crop = _safe_crop(temp_frame, face["bbox"])
                    if crop is not None:
                        imwrite_unicode(os.path.join(cluster_dir, f"{frame['frame']}_{j}.png"), crop)
