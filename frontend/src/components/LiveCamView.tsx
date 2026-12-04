import React, { useEffect, useRef, useState } from "react";
import { Camera, Play, Square, Video } from "lucide-react";
import { buildWsUrl, uploadMedia } from "../api";
import { t } from "../i18n";
import type { CameraInfo, Lang, MediaInfo, ProcessingOptions } from "../types";
import { MediaDropzone } from "./MediaDropzone";
import { OptionsPanel } from "./OptionsPanel";

interface LiveCamViewProps {
  lang: Lang;
  sourceMedia: MediaInfo | null;
  onSourceChange: (m: MediaInfo | null) => void;
  options: ProcessingOptions;
  onOptionsChange: (opts: ProcessingOptions) => void;
  cameras: CameraInfo[];
}

export const LiveCamView: React.FC<LiveCamViewProps> = ({
  lang,
  sourceMedia,
  onSourceChange,
  options,
  onOptionsChange,
  cameras,
}) => {
  const inputCameras = cameras.filter(
    (c) => !c.name.toLowerCase().includes("virtual")
  );
  const [camMode, setCamMode] = useState<"browser" | "server">(
    inputCameras.length > 0 ? "server" : "browser"
  );
  const [serverCamIdx, setServerCamIdx] = useState<number>(
    inputCameras[0]?.index ?? 0
  );
  const camModeUserPickedRef = useRef(false);
  const [running, setRunning] = useState(false);
  const [wsConnected, setWsConnected] = useState(false);
  const [vcamActive, setVcamActive] = useState(false);
  const [vcamDevice, setVcamDevice] = useState<string | null>(null);
  const [stats, setStats] = useState<{ fps: number; latency_ms: number }>({
    fps: 0,
    latency_ms: 0,
  });
  const [outputFrameUrl, setOutputFrameUrl] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const captureCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const runningRef = useRef(false);
  const awaitingResponseRef = useRef(false);
  const prevFrameUrlRef = useRef<string | null>(null);

  const stopLive = () => {
    runningRef.current = false;
    setRunning(false);
    awaitingResponseRef.current = false;

    if (wsRef.current) {
      try {
        if (wsRef.current.readyState === WebSocket.OPEN) {
          wsRef.current.send(
            JSON.stringify({ type: "server_camera", action: "stop" })
          );
        }
        wsRef.current.close();
      } catch {
        // ignore
      }
      wsRef.current = null;
    }
    setWsConnected(false);
    setVcamActive(false);
    setVcamDevice(null);

    if (streamRef.current) {
      streamRef.current.getTracks().forEach((tr) => tr.stop());
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
  };

  useEffect(() => {
    if (inputCameras.length > 0) {
      if (!inputCameras.some((c) => c.index === serverCamIdx)) {
        setServerCamIdx(inputCameras[0].index);
      }
      if (!runningRef.current && !camModeUserPickedRef.current) {
        setCamMode("server");
      }
    }
  }, [cameras]);

  useEffect(() => {
    const onVisibility = () => {
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(
          JSON.stringify({ type: "visibility", hidden: document.hidden })
        );
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      stopLive();
      if (prevFrameUrlRef.current) {
        URL.revokeObjectURL(prevFrameUrlRef.current);
      }
    };
  }, []);

  // Push live option / source updates immediately while streaming
  useEffect(() => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({
          type: "config",
          source_media_id: sourceMedia ? sourceMedia.media_id : null,
          options,
        })
      );
    }
  }, [options, sourceMedia]);

  const sendNextBrowserFrame = () => {
    if (!runningRef.current || awaitingResponseRef.current) return;
    const ws = wsRef.current;
    const video = videoRef.current;
    const canvas = captureCanvasRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN || !video || !canvas) return;
    if (video.videoWidth === 0 || video.videoHeight === 0) {
      window.setTimeout(sendNextBrowserFrame, 40);
      return;
    }

    const maxW = 640;
    const scale = Math.min(1, maxW / video.videoWidth);
    const w = Math.max(1, Math.round(video.videoWidth * scale));
    const h = Math.max(1, Math.round(video.videoHeight * scale));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.drawImage(video, 0, 0, w, h);

    awaitingResponseRef.current = true;
    canvas.toBlob(
      (blob) => {
        if (!blob || !runningRef.current || !wsRef.current) {
          awaitingResponseRef.current = false;
          return;
        }
        if (wsRef.current.readyState === WebSocket.OPEN) {
          wsRef.current.send(blob);
        } else {
          awaitingResponseRef.current = false;
        }
      },
      "image/jpeg",
      0.82
    );
  };

  const startLive = async () => {
    setErrorMsg(null);
    if (!sourceMedia) {
      setErrorMsg(t(lang, "selectSourceFirst"));
      return;
    }
    stopLive();

    if (camMode === "browser") {
      try {
        const mediaStream = await navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 960 }, height: { ideal: 540 } },
          audio: false,
        });
        streamRef.current = mediaStream;
        if (videoRef.current) {
          videoRef.current.srcObject = mediaStream;
          await videoRef.current.play();
        }
      } catch (err) {
        setErrorMsg(
          err instanceof Error
            ? `Camera access error: ${err.message}`
            : "Camera access denied"
        );
        return;
      }
    }

    const ws = new WebSocket(buildWsUrl("/api/ws/live"));
    ws.binaryType = "blob";
    wsRef.current = ws;
    runningRef.current = true;
    setRunning(true);

    ws.onopen = () => {
      setWsConnected(true);
      ws.send(
        JSON.stringify({
          type: "config",
          source_media_id: sourceMedia.media_id,
          options,
        })
      );
      ws.send(JSON.stringify({ type: "visibility", hidden: document.hidden }));
      if (camMode === "server") {
        ws.send(
          JSON.stringify({
            type: "server_camera",
            action: "start",
            camera_index: serverCamIdx,
          })
        );
      } else {
        sendNextBrowserFrame();
      }
    };

    ws.onmessage = (event) => {
      if (typeof event.data === "string") {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === "stats") {
            setStats({ fps: msg.fps || 0, latency_ms: msg.latency_ms || 0 });
            setVcamActive(Boolean(msg.virtual_cam_active));
            setVcamDevice(msg.virtual_cam_device || null);
            if (msg.warning) {
              setErrorMsg(msg.warning);
            } else if (msg.source_face_detected) {
              setErrorMsg((prev) =>
                prev &&
                (prev.includes("No face detected") ||
                  prev.includes("OBS Virtual Camera"))
                  ? null
                  : prev
              );
            }
          } else if (msg.type === "error") {
            setErrorMsg(msg.message);
          }
        } catch {
          // ignore
        }
        return;
      }

      if (event.data instanceof Blob) {
        if (!document.hidden || camMode === "browser") {
          const nextUrl = URL.createObjectURL(event.data);
          if (prevFrameUrlRef.current) URL.revokeObjectURL(prevFrameUrlRef.current);
          prevFrameUrlRef.current = nextUrl;
          setOutputFrameUrl(nextUrl);
        }

        if (camMode === "browser" && runningRef.current) {
          awaitingResponseRef.current = false;
          window.setTimeout(sendNextBrowserFrame, 0);
        }
      }
    };

    ws.onerror = () => {
      setErrorMsg("WebSocket connection error");
    };

    ws.onclose = () => {
      setWsConnected(false);
      if (runningRef.current) {
        stopLive();
      }
    };
  };

  const handleUploadSource = async (file: File) => {
    setErrorMsg(null);
    try {
      const m = await uploadMedia(file, "source");
      onSourceChange(m);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <div className="live-grid">
      <div>
        <div className="panel">
          <div className="panel-header">
            <h2 className="panel-title">
              <Camera size={15} />
              <span>{t(lang, "sourceFace")}</span>
            </h2>
          </div>

          <MediaDropzone
            title={t(lang, "sourceFace")}
            emptyLabel={t(lang, "dropSource")}
            accept="image/*"
            media={sourceMedia}
            onFileSelected={handleUploadSource}
            onClear={() => onSourceChange(null)}
          />

          <div className="control-group" style={{ marginTop: 14 }}>
            <div className="seg-group" style={{ width: "100%" }}>
              <button
                type="button"
                className={`seg-btn ${camMode === "browser" ? "active" : ""}`}
                style={{ flex: 1 }}
                disabled={running}
                onClick={() => {
                  camModeUserPickedRef.current = true;
                  setCamMode("browser");
                }}
              >
                {t(lang, "liveModeBrowser")}
              </button>
              <button
                type="button"
                className={`seg-btn ${camMode === "server" ? "active" : ""}`}
                style={{ flex: 1 }}
                disabled={running || inputCameras.length === 0}
                onClick={() => {
                  camModeUserPickedRef.current = true;
                  setCamMode("server");
                }}
              >
                {t(lang, "liveModeServer")}
              </button>
            </div>

            {camMode === "server" && inputCameras.length > 0 && (
              <select
                value={serverCamIdx}
                disabled={running}
                onChange={(e) => setServerCamIdx(Number(e.target.value))}
              >
                {inputCameras.map((cam) => (
                  <option key={cam.index} value={cam.index}>
                    #{cam.index} {cam.name}
                  </option>
                ))}
              </select>
            )}

            <label className="toggle-item">
              <input
                type="checkbox"
                checked={options.virtual_cam}
                onChange={(e) =>
                  onOptionsChange({ ...options, virtual_cam: e.target.checked })
                }
              />
              <span>{t(lang, "virtualCam")}</span>
            </label>

            {camMode === "browser" && options.virtual_cam && (
              <div style={{ fontSize: 11.5, color: "var(--warning)", lineHeight: 1.35 }}>
                {t(lang, "browserMinimizeHint")}
              </div>
            )}

            {running ? (
              <button type="button" className="btn btn-danger" onClick={stopLive}>
                <Square size={14} />
                <span>{t(lang, "stopLive")}</span>
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-primary"
                onClick={startLive}
                disabled={!sourceMedia}
              >
                <Play size={14} />
                <span>{t(lang, "startLive")}</span>
              </button>
            )}
          </div>
        </div>

        <div className="panel">
          <OptionsPanel
            lang={lang}
            options={options}
            onChange={onOptionsChange}
            mode="live"
          />
        </div>
      </div>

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
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <span className={`status-pill ${wsConnected ? "ok" : ""}`}>
              <span className="dot" />
              <span>{wsConnected ? t(lang, "wsConnected") : t(lang, "wsDisconnected")}</span>
            </span>
            {vcamActive && (
              <span className="status-pill ok">
                <span className="dot" />
                <span>{vcamDevice || "OBS Virtual Camera"}</span>
              </span>
            )}
          </div>
          <div style={{ display: "flex", gap: 10 }} className="tabular">
            <span className="badge">{stats.fps.toFixed(1)} FPS</span>
            <span className="badge">{stats.latency_ms.toFixed(0)} ms</span>
          </div>
        </div>

        <div className="viewport-box">
          {outputFrameUrl ? (
            <img src={outputFrameUrl} alt="Live output" />
          ) : (
            <div className="dropzone-empty">
              <Video size={30} />
              <span>{t(lang, "liveSourceInfo")}</span>
            </div>
          )}
        </div>

        <video ref={videoRef} playsInline muted style={{ display: "none" }} />
        <canvas ref={captureCanvasRef} style={{ display: "none" }} />
      </div>
    </div>
  );
};
