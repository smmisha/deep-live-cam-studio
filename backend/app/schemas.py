"""Pydantic schemas for the Deep-Live-Cam HTTP and WebSocket API."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

EnhancerType = Literal["none", "gfpgan", "gpen256", "gpen512"]
VideoEncoderType = Literal["libx264", "libx265", "libvpx-vp9"]
MediaRole = Literal["source", "target"]
JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]


class FaceMappingItem(BaseModel):
    target_id: int = Field(..., ge=0)
    source_media_id: str = Field(..., min_length=1)


class ProcessingOptionsSchema(BaseModel):
    enhancer: EnhancerType = "none"
    many_faces: bool = False
    map_faces: bool = False
    face_mappings: List[FaceMappingItem] = Field(default_factory=list)
    poisson_blend: bool = False
    color_correction: bool = False
    nsfw_filter: bool = False
    opacity: float = Field(1.0, ge=0.0, le=1.0)
    sharpness: float = Field(0.0, ge=0.0, le=5.0)
    mouth_mask: bool = False
    mouth_mask_size: float = Field(0.0, ge=0.0, le=100.0)
    show_mouth_mask_box: bool = False
    keep_fps: bool = True
    keep_audio: bool = True
    keep_frames: bool = False
    video_encoder: VideoEncoderType = "libx264"
    video_quality: int = Field(18, ge=0, le=51)
    live_mirror: bool = False
    show_fps: bool = False
    virtual_cam: bool = False
    execution_provider: Optional[str] = None


class MediaInfoResponse(BaseModel):
    media_id: str
    role: MediaRole
    filename: str
    kind: Literal["image", "video"]
    size_bytes: int
    width: int
    height: int
    fps: Optional[float] = None
    frame_count: Optional[int] = None
    duration_sec: Optional[float] = None
    file_url: str
    thumbnail_url: str
    created_at: str


class DetectFacesRequest(BaseModel):
    media_id: str = Field(..., min_length=1)
    max_video_samples: int = Field(24, ge=1, le=60)


class DetectedFaceResponse(BaseModel):
    id: int
    bbox: List[float]
    det_score: float
    sample_count: int
    thumbnail_url: str


class DetectFacesResponse(BaseModel):
    media_id: str
    faces: List[DetectedFaceResponse]


class PreviewRequest(BaseModel):
    source_media_id: Optional[str] = None
    target_media_id: str = Field(..., min_length=1)
    frame_number: int = Field(0, ge=0)
    options: ProcessingOptionsSchema = Field(default_factory=ProcessingOptionsSchema)


class JobCreateRequest(BaseModel):
    source_media_id: Optional[str] = None
    target_media_id: str = Field(..., min_length=1)
    options: ProcessingOptionsSchema = Field(default_factory=ProcessingOptionsSchema)


class JobResponse(BaseModel):
    job_id: str
    status: JobStatus
    target_kind: Literal["image", "video"]
    progress_current: int = 0
    progress_total: int = 0
    progress_percent: float = 0.0
    stage_message: str = ""
    logs: List[str] = Field(default_factory=list)
    created_at: str
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    elapsed_sec: Optional[float] = None
    error: Optional[str] = None
    output_filename: Optional[str] = None
    result_url: Optional[str] = None


class HealthResponse(BaseModel):
    status: Literal["ok"]
    accelerator: str
    default_provider: str
    available_providers: List[str]
    onnx_providers: List[str]
    ffmpeg_available: bool
    ffprobe_available: bool
    ffmpeg_encoders: List[str]
    models: Dict[str, Any]
    insightface_buffalo_l: bool
    cameras: List[Dict[str, Any]]
    virtual_camera: Dict[str, Any] = Field(default_factory=dict)
