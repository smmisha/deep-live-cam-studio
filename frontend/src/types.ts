export type EnhancerType = "none" | "gfpgan" | "gpen256" | "gpen512";
export type VideoEncoderType = "libx264" | "libx265" | "libvpx-vp9";
export type MediaRole = "source" | "target";
export type JobStatus = "queued" | "running" | "completed" | "failed" | "cancelled";
export type AppTab = "studio" | "live" | "diagnostics";
export type Lang = "ru" | "en";

export interface FaceMappingItem {
  target_id: number;
  source_media_id: string;
}

export interface ProcessingOptions {
  enhancer: EnhancerType;
  many_faces: boolean;
  map_faces: boolean;
  face_mappings: FaceMappingItem[];
  poisson_blend: boolean;
  color_correction: boolean;
  nsfw_filter: boolean;
  opacity: number;
  sharpness: number;
  mouth_mask: boolean;
  mouth_mask_size: number;
  show_mouth_mask_box: boolean;
  keep_fps: boolean;
  keep_audio: boolean;
  keep_frames: boolean;
  video_encoder: VideoEncoderType;
  video_quality: number;
  live_mirror: boolean;
  show_fps: boolean;
  virtual_cam: boolean;
  execution_provider: string | null;
}

export interface MediaInfo {
  media_id: string;
  role: MediaRole;
  filename: string;
  kind: "image" | "video";
  size_bytes: number;
  width: number;
  height: number;
  fps: number | null;
  frame_count: number | null;
  duration_sec: number | null;
  file_url: string;
  thumbnail_url: string;
  created_at: string;
}

export interface DetectedFace {
  id: number;
  bbox: number[];
  det_score: number;
  sample_count: number;
  thumbnail_url: string;
}

export interface JobInfo {
  job_id: string;
  status: JobStatus;
  target_kind: "image" | "video";
  progress_current: number;
  progress_total: number;
  progress_percent: number;
  stage_message: string;
  logs: string[];
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  elapsed_sec: number | null;
  error: string | null;
  output_filename: string | null;
  result_url: string | null;
}

export interface ModelStatus {
  present: boolean;
  size_bytes: number;
  expected_bytes: number | null;
}

export interface CameraInfo {
  index: number;
  name: string;
}

export interface HealthDiagnostics {
  status: "ok";
  accelerator: string;
  default_provider: string;
  available_providers: string[];
  onnx_providers: string[];
  ffmpeg_available: boolean;
  ffprobe_available: boolean;
  ffmpeg_encoders: string[];
  models: Record<string, ModelStatus>;
  insightface_buffalo_l: boolean;
  cameras: CameraInfo[];
  virtual_camera?: {
    package_installed: boolean;
    driver_available: boolean;
    device_name: string | null;
  };
}

export const DEFAULT_OPTIONS: ProcessingOptions = {
  enhancer: "none",
  many_faces: false,
  map_faces: false,
  face_mappings: [],
  poisson_blend: false,
  color_correction: false,
  nsfw_filter: false,
  opacity: 1.0,
  sharpness: 0.0,
  mouth_mask: false,
  mouth_mask_size: 0.0,
  show_mouth_mask_box: false,
  keep_fps: true,
  keep_audio: true,
  keep_frames: false,
  video_encoder: "libx264",
  video_quality: 18,
  live_mirror: false,
  show_fps: true,
  virtual_cam: false,
  execution_provider: null,
};
