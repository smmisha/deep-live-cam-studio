import React, { useEffect, useRef, useState } from "react";
import {
  ArrowLeftRight,
  Download,
  Eye,
  Play,
  RefreshCw,
  ScanFace,
  SlidersHorizontal,
  Sparkles,
  Square,
  Users,
} from "lucide-react";
import {
  buildWsUrl,
  cancelJob,
  createJob,
  detectFaces,
  fetchRandomFace,
  listJobs,
  renderPreview,
  uploadMedia,
} from "../api";
import { t } from "../i18n";
import type {
  DetectedFace,
  JobInfo,
  Lang,
  MediaInfo,
  ProcessingOptions,
} from "../types";
import { MediaDropzone } from "./MediaDropzone";
import { OptionsPanel } from "./OptionsPanel";

interface StudioViewProps {
  lang: Lang;
  sourceMedia: MediaInfo | null;
  onSourceChange: (m: MediaInfo | null) => void;
  options: ProcessingOptions;
  onOptionsChange: (opts: ProcessingOptions) => void;
}

type ViewMode = "original" | "preview" | "compare" | "result";

export const StudioView: React.FC<StudioViewProps> = ({
  lang,
  sourceMedia,
  onSourceChange,
  options,
  onOptionsChange,
}) => {
  const [targetMedia, setTargetMedia] = useState<MediaInfo | null>(null);
  const [detectedFaces, setDetectedFaces] = useState<DetectedFace[]>([]);
  const [mappedSources, setMappedSources] = useState<Record<number, MediaInfo>>({});
  const [detecting, setDetecting] = useState(false);

  const [frameNumber, setFrameNumber] = useState(0);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [viewMode, setViewMode] = useState<ViewMode>("original");
  const [compareSplit, setCompareSplit] = useState(50);

  const [jobs, setJobs] = useState<JobInfo[]>([]);
  const [activeJob, setActiveJob] = useState<JobInfo | null>(null);
  const [uploading, setUploading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const prevPreviewUrlRef = useRef<string | null>(null);

  useEffect(() => {
    listJobs()
      .then((items) => setJobs(items))
      .catch(() => {});
    return () => {
      if (wsRef.current) wsRef.current.close();
      if (prevPreviewUrlRef.current) URL.revokeObjectURL(prevPreviewUrlRef.current);
    };
  }, []);

  const updatePreviewBlob = (nextUrl: string | null) => {
    if (prevPreviewUrlRef.current) {
      URL.revokeObjectURL(prevPreviewUrlRef.current);
    }
    prevPreviewUrlRef.current = nextUrl;
    setPreviewUrl(nextUrl);
  };

  const handleUploadSource = async (file: File) => {
    setErrorMsg(null);
    setUploading(true);
    try {
      const m = await uploadMedia(file, "source");
      onSourceChange(m);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setUploading(false);
    }
  };

  const handleUploadTarget = async (file: File) => {
    setErrorMsg(null);
    setUploading(true);
    try {
      const m = await uploadMedia(file, "target");
      setTargetMedia(m);
      setFrameNumber(0);
      setDetectedFaces([]);
      setMappedSources({});
      updatePreviewBlob(null);
      setViewMode("original");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setUploading(false);
    }
  };

  const handleRandomFace = async () => {
    setErrorMsg(null);
    setUploading(true);
    try {
      const m = await fetchRandomFace();
      onSourceChange(m);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setUploading(false);
    }
  };

  const handleSwapSlots = () => {
    if (!sourceMedia || !targetMedia || targetMedia.kind !== "image") return;
    const oldSrc = sourceMedia;
    const oldTgt = targetMedia;
    onSourceChange(oldTgt);
    setTargetMedia(oldSrc);
    updatePreviewBlob(null);
    setViewMode("original");
  };

  const syncFaceMappingsToOptions = (mappingDict: Record<number, MediaInfo>) => {
    const face_mappings = Object.entries(mappingDict).map(([tid, src]) => ({
      target_id: Number(tid),
      source_media_id: src.media_id,
    }));
    onOptionsChange({ ...options, face_mappings });
  };

  const handleDetectFaces = async () => {
    if (!targetMedia) {
      setErrorMsg(t(lang, "selectTargetFirst"));
      return;
    }
    setErrorMsg(null);
    setDetecting(true);
    try {
      const faces = await detectFaces(targetMedia.media_id);
      setDetectedFaces(faces);
      if (faces.length === 0) {
        setErrorMsg(t(lang, "noFacesFound"));
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setDetecting(false);
    }
  };

  const handleAssignFaceSource = async (targetId: number, file: File) => {
    setErrorMsg(null);
    try {
      const uploaded = await uploadMedia(file, "source");
      const next = { ...mappedSources, [targetId]: uploaded };
      setMappedSources(next);
      syncFaceMappingsToOptions(next);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleRenderPreview = async (targetFrameNum?: number) => {
    if (!targetMedia) {
      setErrorMsg(t(lang, "selectTargetFirst"));
      return;
    }
    if (!options.map_faces && !sourceMedia) {
      setErrorMsg(t(lang, "selectSourceFirst"));
      return;
    }
    setErrorMsg(null);
    setPreviewBusy(true);
    try {
      const res = await renderPreview({
        source_media_id: sourceMedia ? sourceMedia.media_id : null,
        target_media_id: targetMedia.media_id,
        frame_number: targetFrameNum ?? frameNumber,
        options,
      });
      updatePreviewBlob(res.blobUrl);
      if (viewMode === "original" || viewMode === "result") {
        setViewMode("preview");
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setPreviewBusy(false);
    }
  };

  const subscribeJobWs = (jobId: string) => {
    if (wsRef.current) wsRef.current.close();
    const ws = new WebSocket(buildWsUrl(`/api/ws/jobs/${jobId}`));
    wsRef.current = ws;

    ws.onmessage = (event) => {
      try {
        const payload: JobInfo = JSON.parse(event.data);
        setActiveJob(payload);
        setJobs((prev) => {
          const filtered = prev.filter((j) => j.job_id !== payload.job_id);
          return [payload, ...filtered];
        });
        if (payload.status === "completed") {
          setViewMode("result");
          ws.close();
        } else if (payload.status === "failed" || payload.status === "cancelled") {
          if (payload.error) setErrorMsg(payload.error);
          ws.close();
        }
      } catch {
        // ignore parse errors
      }
    };
  };

  const handleStartJob = async () => {
    if (!targetMedia) {
      setErrorMsg(t(lang, "selectTargetFirst"));
      return;
    }
    if (!options.map_faces && !sourceMedia) {
      setErrorMsg(t(lang, "selectSourceFirst"));
      return;
    }
    setErrorMsg(null);
    try {
      const job = await createJob({
        source_media_id: sourceMedia ? sourceMedia.media_id : null,
        target_media_id: targetMedia.media_id,
        options,
      });
      setActiveJob(job);
      setJobs((prev) => [job, ...prev.filter((j) => j.job_id !== job.job_id)]);
      subscribeJobWs(job.job_id);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleCancelJob = async () => {
    if (!activeJob) return;
    try {
      const updated = await cancelJob(activeJob.job_id);
      setActiveJob(updated);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const isRunning =
    activeJob?.status === "queued" || activeJob?.status === "running";
  const resultReady = activeJob?.status === "completed" && activeJob.result_url;
  const maxFrames = Math.max(0, (targetMedia?.frame_count || 1) - 1);

  return (
    <div className="studio-grid">
      {/* Left column: inputs & options */}
      <div>
        <div className="panel">
          <div className="panel-header">
            <h2 className="panel-title">
              <Users size={15} />
              <span>{t(lang, "mediaSection")}</span>
            </h2>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={handleRandomFace}
              disabled={uploading}
              title={t(lang, "randomFace")}
            >
              <Sparkles size={13} />
              <span>{t(lang, "randomFace")}</span>
            </button>
          </div>

          <div className="media-slots">
            <MediaDropzone
              title={t(lang, "sourceFace")}
              emptyLabel={t(lang, "dropSource")}
              accept="image/*"
              media={sourceMedia}
              disabled={uploading}
              onFileSelected={handleUploadSource}
              onClear={() => onSourceChange(null)}
            />

            <button
              type="button"
              className="btn btn-secondary btn-icon"
              onClick={handleSwapSlots}
              disabled={!sourceMedia || !targetMedia || targetMedia.kind !== "image"}
              title={t(lang, "swapMedia")}
            >
              <ArrowLeftRight size={15} />
            </button>

            <MediaDropzone
              title={t(lang, "targetMedia")}
              emptyLabel={t(lang, "dropTarget")}
              accept="image/*,video/*"
              media={targetMedia}
              disabled={uploading}
              onFileSelected={handleUploadTarget}
              onClear={() => {
                setTargetMedia(null);
                updatePreviewBlob(null);
                setDetectedFaces([]);
              }}
            />
          </div>
        </div>

        {options.map_faces && (
          <div className="panel">
            <div className="panel-header">
              <h2 className="panel-title">
                <ScanFace size={15} />
                <span>{t(lang, "mapFaces")}</span>
              </h2>
              <div style={{ display: "flex", gap: 6 }}>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    setMappedSources({});
                    syncFaceMappingsToOptions({});
                  }}
                >
                  {t(lang, "clearMapping")}
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={handleDetectFaces}
                  disabled={!targetMedia || detecting}
                >
                  {detecting ? t(lang, "detecting") : t(lang, "detectFaces")}
                </button>
              </div>
            </div>

            {detectedFaces.length > 0 && (
              <div className="mapper-list">
                {detectedFaces.map((face) => {
                  const assigned = mappedSources[face.id];
                  return (
                    <div className="mapper-row" key={face.id}>
                      <img
                        className="mapper-thumb"
                        src={face.thumbnail_url}
                        alt={`Target face ${face.id}`}
                      />
                      <div style={{ flex: 1, minWidth: 0 }}>
                        <div style={{ fontSize: 12, fontWeight: 600 }}>
                          {t(lang, "targetFaceLabel")} #{face.id + 1}
                        </div>
                        <div className="media-meta tabular">
                          score {(face.det_score * 100).toFixed(0)}% · {face.sample_count}x
                        </div>
                      </div>
                      {assigned && (
                        <img
                          className="mapper-thumb"
                          src={assigned.thumbnail_url}
                          alt={assigned.filename}
                        />
                      )}
                      <label className="btn btn-secondary btn-sm" style={{ cursor: "pointer" }}>
                        <span>{t(lang, "assignSource")}</span>
                        <input
                          type="file"
                          accept="image/*"
                          hidden
                          onChange={(e) => {
                            const f = e.target.files?.[0];
                            if (f) handleAssignFaceSource(face.id, f);
                            e.target.value = "";
                          }}
                        />
                      </label>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        <div className="panel">
          <div className="panel-header">
            <h2 className="panel-title">
              <SlidersHorizontal size={15} />
              <span>{t(lang, "parametersSection")}</span>
            </h2>
          </div>
          <OptionsPanel
            lang={lang}
            options={options}
            onChange={onOptionsChange}
            mode="studio"
            isVideoTarget={targetMedia?.kind === "video"}
          />
        </div>
      </div>

      {/* Right column: preview canvas, actions, progress, history */}
      <div>
        <div className="panel">
          {errorMsg && (
            <div className="error-banner" role="alert">
              <span>{errorMsg}</span>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setErrorMsg(null)}
              >
                ×
              </button>
            </div>
          )}

          <div className="stage-toolbar">
            <div className="seg-group">
              <button
                type="button"
                className={`seg-btn ${viewMode === "original" ? "active" : ""}`}
                onClick={() => setViewMode("original")}
              >
                {t(lang, "viewOriginal")}
              </button>
              <button
                type="button"
                className={`seg-btn ${viewMode === "preview" ? "active" : ""}`}
                onClick={() => setViewMode("preview")}
                disabled={!previewUrl}
              >
                {t(lang, "viewPreview")}
              </button>
              <button
                type="button"
                className={`seg-btn ${viewMode === "compare" ? "active" : ""}`}
                onClick={() => setViewMode("compare")}
                disabled={!previewUrl || !targetMedia || targetMedia.kind !== "image"}
              >
                {t(lang, "viewCompare")}
              </button>
              <button
                type="button"
                className={`seg-btn ${viewMode === "result" ? "active" : ""}`}
                onClick={() => setViewMode("result")}
                disabled={!resultReady}
              >
                {t(lang, "viewResult")}
              </button>
            </div>

            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => handleRenderPreview()}
                disabled={!targetMedia || previewBusy}
              >
                {previewBusy ? (
                  <RefreshCw size={14} />
                ) : (
                  <Eye size={14} />
                )}
                <span>
                  {previewBusy ? t(lang, "renderingPreview") : t(lang, "refreshPreview")}
                </span>
              </button>

              {isRunning ? (
                <button
                  type="button"
                  className="btn btn-danger"
                  onClick={handleCancelJob}
                >
                  <Square size={14} />
                  <span>{t(lang, "cancelJob")}</span>
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={handleStartJob}
                  disabled={!targetMedia}
                >
                  <Play size={14} />
                  <span>{t(lang, "startJob")}</span>
                </button>
              )}

              {resultReady && activeJob?.result_url && (
                <a
                  className="btn btn-secondary"
                  href={activeJob.result_url}
                  download={activeJob.output_filename || "result"}
                >
                  <Download size={14} />
                  <span>{t(lang, "downloadResult")}</span>
                </a>
              )}
            </div>
          </div>

          <div className="viewport-box">
            {viewMode === "result" && resultReady && activeJob?.result_url ? (
              activeJob.target_kind === "video" ? (
                <video src={activeJob.result_url} controls autoPlay loop />
              ) : (
                <img src={activeJob.result_url} alt="Result" />
              )
            ) : viewMode === "compare" && previewUrl && targetMedia?.kind === "image" ? (
              <div className="compare-container">
                <img src={previewUrl} alt="After" />
                <div
                  className="compare-overlay"
                  style={{ clipPath: `inset(0 ${100 - compareSplit}% 0 0)` }}
                >
                  <img src={targetMedia.file_url} alt="Before" />
                </div>
                <div
                  className="compare-divider"
                  style={{ left: `${compareSplit}%` }}
                />
              </div>
            ) : viewMode === "preview" && previewUrl ? (
              <img src={previewUrl} alt="Preview frame" />
            ) : targetMedia ? (
              targetMedia.kind === "video" ? (
                <video src={targetMedia.file_url} controls />
              ) : (
                <img src={targetMedia.file_url} alt={targetMedia.filename} />
              )
            ) : (
              <div className="dropzone-empty">
                <Eye size={28} />
                <span>{t(lang, "selectTargetFirst")}</span>
              </div>
            )}
          </div>

          {viewMode === "compare" && previewUrl && targetMedia?.kind === "image" && (
            <div className="compare-slider-bar">
              <span>{t(lang, "viewOriginal")}</span>
              <input
                type="range"
                min={0}
                max={100}
                value={compareSplit}
                onChange={(e) => setCompareSplit(Number(e.target.value))}
              />
              <span>{t(lang, "viewPreview")}</span>
            </div>
          )}

          {targetMedia?.kind === "video" && maxFrames > 0 && (
            <div className="compare-slider-bar">
              <span className="tabular">
                {t(lang, "frameSlider")}: {frameNumber} / {maxFrames}
              </span>
              <input
                type="range"
                min={0}
                max={maxFrames}
                value={frameNumber}
                onChange={(e) => setFrameNumber(Number(e.target.value))}
                onMouseUp={() => handleRenderPreview(frameNumber)}
                onTouchEnd={() => handleRenderPreview(frameNumber)}
              />
            </div>
          )}

          {activeJob && (
            <div style={{ marginTop: 14 }}>
              <div className="field-label" style={{ marginBottom: 6 }}>
                <span>
                  {activeJob.status.toUpperCase()} · {activeJob.stage_message}
                </span>
                <span className="tabular">
                  {activeJob.progress_percent.toFixed(1)}%
                  {activeJob.elapsed_sec ? ` · ${activeJob.elapsed_sec}s` : ""}
                </span>
              </div>
              <div className="progress-track">
                <div
                  className="progress-fill"
                  style={{ width: `${activeJob.progress_percent}%` }}
                />
              </div>
              {activeJob.logs.length > 0 && (
                <div className="log-box">
                  {activeJob.logs.map((line, i) => (
                    <div key={i}>{line}</div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        <div className="panel">
          <div className="panel-header">
            <h2 className="panel-title">{t(lang, "jobsHistory")}</h2>
          </div>
          {jobs.length === 0 ? (
            <div style={{ color: "var(--text-muted)", fontSize: 13 }}>
              {t(lang, "noJobs")}
            </div>
          ) : (
            <div className="job-list">
              {jobs.slice(0, 8).map((job) => (
                <div className="job-item" key={job.job_id}>
                  <div>
                    <div style={{ fontSize: 13, fontWeight: 500 }}>
                      #{job.job_id} · {job.target_kind}
                    </div>
                    <div className="media-meta tabular">
                      {job.stage_message}
                      {job.elapsed_sec ? ` · ${job.elapsed_sec}s` : ""}
                    </div>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <span
                      className={`badge ${
                        job.status === "completed"
                          ? "ok"
                          : job.status === "failed"
                            ? "warn"
                            : ""
                      }`}
                    >
                      {job.status}
                    </span>
                    {job.status === "completed" && job.result_url && (
                      <a
                        className="btn btn-secondary btn-sm"
                        href={job.result_url}
                        download={job.output_filename || "result"}
                      >
                        <Download size={13} />
                      </a>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
