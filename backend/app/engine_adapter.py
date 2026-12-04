"""Adapter translating API schemas to Deep-Live-Cam engine parameters."""

from __future__ import annotations

from typing import Optional

from .config import ensure_dlc_imported
from .schemas import ProcessingOptionsSchema
from .storage import MediaStorage

ensure_dlc_imported()

from modules import engine  # noqa: E402


def build_processing_params(
    *,
    storage: MediaStorage,
    source_media_id: Optional[str],
    target_media_id: Optional[str],
    output_path: Optional[str],
    options: ProcessingOptionsSchema,
) -> engine.ProcessingParams:
    source_path: Optional[str] = None
    if source_media_id:
        source_path = storage.get(source_media_id).file_path

    target_path: Optional[str] = None
    if target_media_id:
        target_path = storage.get(target_media_id).file_path

    face_mappings: list[engine.FaceMappingInput] = []
    if options.map_faces and options.face_mappings:
        for item in options.face_mappings:
            src_item = storage.get(item.source_media_id)
            if src_item.kind != "image":
                raise ValueError("Mapped source media must be an image")
            emb = None
            if target_media_id:
                emb = storage.get_cached_face_embedding(target_media_id, item.target_id)
            face_mappings.append(
                engine.FaceMappingInput(
                    target_id=item.target_id,
                    source_path=src_item.file_path,
                    target_embedding=emb,
                )
            )

    return engine.ProcessingParams(
        source_path=source_path,
        target_path=target_path,
        output_path=output_path,
        enhancer=options.enhancer,
        many_faces=options.many_faces,
        map_faces=options.map_faces,
        face_mappings=face_mappings,
        poisson_blend=options.poisson_blend,
        color_correction=options.color_correction,
        nsfw_filter=options.nsfw_filter,
        opacity=options.opacity,
        sharpness=options.sharpness,
        mouth_mask=options.mouth_mask,
        mouth_mask_size=options.mouth_mask_size,
        show_mouth_mask_box=options.show_mouth_mask_box,
        keep_fps=options.keep_fps,
        keep_audio=options.keep_audio,
        keep_frames=options.keep_frames,
        video_encoder=options.video_encoder,
        video_quality=options.video_quality,
        live_mirror=options.live_mirror,
        show_fps=options.show_fps,
        virtual_cam=options.virtual_cam,
        execution_provider=options.execution_provider,
    )
