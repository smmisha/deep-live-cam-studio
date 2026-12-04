import type {
  DetectedFace,
  HealthDiagnostics,
  JobInfo,
  MediaInfo,
  MediaRole,
  ProcessingOptions,
} from "./types";

async function parseError(resp: Response): Promise<string> {
  try {
    const data = await resp.json();
    if (typeof data?.detail === "string") return data.detail;
  } catch {
    // ignore json parse failure
  }
  return `HTTP ${resp.status} ${resp.statusText}`;
}

export async function fetchHealth(): Promise<HealthDiagnostics> {
  const resp = await fetch("/api/health");
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function uploadMedia(file: File, role: MediaRole): Promise<MediaInfo> {
  const form = new FormData();
  form.append("role", role);
  form.append("file", file);
  const resp = await fetch("/api/media/upload", { method: "POST", body: form });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function fetchRandomFace(): Promise<MediaInfo> {
  const resp = await fetch("/api/media/random-face", { method: "POST" });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function detectFaces(mediaId: string): Promise<DetectedFace[]> {
  const resp = await fetch("/api/faces/detect", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ media_id: mediaId }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return data.faces;
}

export async function renderPreview(params: {
  source_media_id: string | null;
  target_media_id: string;
  frame_number: number;
  options: ProcessingOptions;
}): Promise<{ blobUrl: string; totalFrames: number; width: number; height: number }> {
  const resp = await fetch("/api/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  const blob = await resp.blob();
  return {
    blobUrl: URL.createObjectURL(blob),
    totalFrames: Number(resp.headers.get("x-total-frames") || "1"),
    width: Number(resp.headers.get("x-frame-width") || "0"),
    height: Number(resp.headers.get("x-frame-height") || "0"),
  };
}

export async function createJob(params: {
  source_media_id: string | null;
  target_media_id: string;
  options: ProcessingOptions;
}): Promise<JobInfo> {
  const resp = await fetch("/api/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function listJobs(): Promise<JobInfo[]> {
  const resp = await fetch("/api/jobs");
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function cancelJob(jobId: string): Promise<JobInfo> {
  const resp = await fetch(`/api/jobs/${jobId}/cancel`, { method: "POST" });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export function buildWsUrl(path: string): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${path}`;
}
