import React from "react";
import { Cpu, HardDrive, Wrench } from "lucide-react";
import { t } from "../i18n";
import type { HealthDiagnostics, Lang } from "../types";

interface DiagnosticsViewProps {
  lang: Lang;
  health: HealthDiagnostics | null;
}

function formatMb(bytes: number): string {
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export const DiagnosticsView: React.FC<DiagnosticsViewProps> = ({ lang, health }) => {
  if (!health) {
    return (
      <div className="panel" style={{ color: "var(--text-secondary)" }}>
        Loading diagnostics...
      </div>
    );
  }

  return (
    <div className="diag-grid">
      <div className="panel">
        <div className="panel-header">
          <h2 className="panel-title">
            <Cpu size={15} />
            <span>{t(lang, "diagHardware")}</span>
          </h2>
        </div>
        <div className="kv-row">
          <span>Accelerator</span>
          <span className="badge ok">{health.accelerator}</span>
        </div>
        <div className="kv-row">
          <span>Default Provider</span>
          <span className="badge">{health.default_provider}</span>
        </div>
        <div className="kv-row">
          <span>ONNX Providers</span>
          <span className="tabular" style={{ fontSize: 12, color: "var(--text-secondary)" }}>
            {health.available_providers.join(", ")}
          </span>
        </div>
        <div className="kv-row">
          <span>InsightFace buffalo_l</span>
          <span className={`badge ${health.insightface_buffalo_l ? "ok" : "warn"}`}>
            {health.insightface_buffalo_l ? t(lang, "modelReady") : t(lang, "modelMissing")}
          </span>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header">
          <h2 className="panel-title">
            <HardDrive size={15} />
            <span>{t(lang, "diagModels")}</span>
          </h2>
        </div>
        {Object.entries(health.models).map(([name, info]) => (
          <div className="kv-row" key={name}>
            <span style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>{name}</span>
            <span className={`badge tabular ${info.present ? "ok" : "warn"}`}>
              {info.present ? formatMb(info.size_bytes) : t(lang, "modelMissing")}
            </span>
          </div>
        ))}
      </div>

      <div className="panel">
        <div className="panel-header">
          <h2 className="panel-title">
            <Wrench size={15} />
            <span>{t(lang, "diagTools")}</span>
          </h2>
        </div>
        <div className="kv-row">
          <span>FFmpeg</span>
          <span className={`badge ${health.ffmpeg_available ? "ok" : "warn"}`}>
            {health.ffmpeg_available ? t(lang, "modelReady") : t(lang, "modelMissing")}
          </span>
        </div>
        <div className="kv-row">
          <span>FFprobe</span>
          <span className={`badge ${health.ffprobe_available ? "ok" : "warn"}`}>
            {health.ffprobe_available ? t(lang, "modelReady") : t(lang, "modelMissing")}
          </span>
        </div>
        <div className="kv-row">
          <span>HW Encoders</span>
          <span className="tabular" style={{ fontSize: 12, color: "var(--text-secondary)" }}>
            {health.ffmpeg_encoders
              .filter((e) => e.includes("nvenc") || e.includes("amf") || e === "libx264")
              .slice(0, 5)
              .join(", ")}
          </span>
        </div>
        <div className="kv-row">
          <span>Cameras</span>
          <span className="tabular" style={{ fontSize: 12, color: "var(--text-secondary)" }}>
            {health.cameras.length > 0
              ? health.cameras.map((c) => `#${c.index} ${c.name}`).join("; ")
              : "None"}
          </span>
        </div>
        <div className="kv-row">
          <span>{t(lang, "diagVcam")}</span>
          <span
            className={`badge ${
              health.virtual_camera?.driver_available ? "ok" : "warn"
            }`}
          >
            {health.virtual_camera?.driver_available
              ? health.virtual_camera.device_name || t(lang, "modelReady")
              : t(lang, "diagVcamMissing")}
          </span>
        </div>
      </div>
    </div>
  );
};
