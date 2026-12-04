import React from "react";
import { t } from "../i18n";
import type { EnhancerType, Lang, ProcessingOptions, VideoEncoderType } from "../types";

interface OptionsPanelProps {
  lang: Lang;
  options: ProcessingOptions;
  onChange: (next: ProcessingOptions) => void;
  mode: "studio" | "live";
  isVideoTarget?: boolean;
}

export const OptionsPanel: React.FC<OptionsPanelProps> = ({
  lang,
  options,
  onChange,
  mode,
  isVideoTarget,
}) => {
  const set = <K extends keyof ProcessingOptions>(key: K, value: ProcessingOptions[K]) => {
    onChange({ ...options, [key]: value });
  };

  return (
    <div className="control-group">
      <div className="field-row">
        <label className="field-label" htmlFor={`enhancer-${mode}`}>
          <span>{t(lang, "enhancement")}</span>
        </label>
        <select
          id={`enhancer-${mode}`}
          value={options.enhancer}
          onChange={(e) => set("enhancer", e.target.value as EnhancerType)}
        >
          <option value="none">{t(lang, "enhancerNone")}</option>
          <option value="gfpgan">{t(lang, "enhancerGfpgan")}</option>
          <option value="gpen512">{t(lang, "enhancerGpen512")}</option>
          <option value="gpen256">{t(lang, "enhancerGpen256")}</option>
        </select>
      </div>

      <div className="field-row">
        <label className="field-label" htmlFor={`opacity-${mode}`}>
          <span>{t(lang, "opacity")}</span>
          <span className="tabular">{Math.round(options.opacity * 100)}%</span>
        </label>
        <input
          id={`opacity-${mode}`}
          type="range"
          min={0}
          max={100}
          step={1}
          value={Math.round(options.opacity * 100)}
          onChange={(e) => set("opacity", Number(e.target.value) / 100)}
        />
      </div>

      <div className="field-row">
        <label className="field-label" htmlFor={`sharpness-${mode}`}>
          <span>{t(lang, "sharpness")}</span>
          <span className="tabular">{options.sharpness.toFixed(1)}</span>
        </label>
        <input
          id={`sharpness-${mode}`}
          type="range"
          min={0}
          max={50}
          step={1}
          value={Math.round(options.sharpness * 10)}
          onChange={(e) => set("sharpness", Number(e.target.value) / 10)}
        />
      </div>

      <div className="field-row">
        <label className="field-label" htmlFor={`mouth-${mode}`}>
          <span>{t(lang, "mouthMask")}</span>
          <span className="tabular">{Math.round(options.mouth_mask_size)}%</span>
        </label>
        <input
          id={`mouth-${mode}`}
          type="range"
          min={0}
          max={100}
          step={1}
          value={Math.round(options.mouth_mask_size)}
          onChange={(e) => {
            const val = Number(e.target.value);
            onChange({
              ...options,
              mouth_mask_size: val,
              mouth_mask: val > 0,
            });
          }}
        />
      </div>

      <div className="toggle-grid">
        <label className="toggle-item">
          <input
            type="checkbox"
            checked={options.many_faces}
            onChange={(e) => set("many_faces", e.target.checked)}
          />
          <span>{t(lang, "manyFaces")}</span>
        </label>

        <label className="toggle-item">
          <input
            type="checkbox"
            checked={options.poisson_blend}
            onChange={(e) => set("poisson_blend", e.target.checked)}
          />
          <span>{t(lang, "poissonBlend")}</span>
        </label>

        {mode === "studio" && (
          <label className="toggle-item">
            <input
              type="checkbox"
              checked={options.map_faces}
              onChange={(e) => set("map_faces", e.target.checked)}
            />
            <span>{t(lang, "mapFaces")}</span>
          </label>
        )}

        <label className="toggle-item">
          <input
            type="checkbox"
            checked={options.show_mouth_mask_box}
            onChange={(e) => set("show_mouth_mask_box", e.target.checked)}
          />
          <span>{t(lang, "showMouthBox")}</span>
        </label>

        {mode === "live" && (
          <>
            <label className="toggle-item">
              <input
                type="checkbox"
                checked={options.live_mirror}
                onChange={(e) => set("live_mirror", e.target.checked)}
              />
              <span>{t(lang, "liveMirror")}</span>
            </label>
            <label className="toggle-item">
              <input
                type="checkbox"
                checked={options.show_fps}
                onChange={(e) => set("show_fps", e.target.checked)}
              />
              <span>{t(lang, "showFps")}</span>
            </label>
            <label className="toggle-item" style={{ gridColumn: "1 / -1" }}>
              <input
                type="checkbox"
                checked={options.virtual_cam}
                onChange={(e) => set("virtual_cam", e.target.checked)}
              />
              <span>{t(lang, "virtualCam")}</span>
            </label>
          </>
        )}

        {mode === "studio" && (
          <>
            <label className="toggle-item">
              <input
                type="checkbox"
                checked={options.nsfw_filter}
                onChange={(e) => set("nsfw_filter", e.target.checked)}
              />
              <span>{t(lang, "nsfwFilter")}</span>
            </label>

            <label className="toggle-item">
              <input
                type="checkbox"
                checked={options.color_correction}
                onChange={(e) => set("color_correction", e.target.checked)}
              />
              <span>{t(lang, "colorCorrection")}</span>
            </label>
          </>
        )}

        {mode === "studio" && isVideoTarget && (
          <>
            <label className="toggle-item">
              <input
                type="checkbox"
                checked={options.keep_fps}
                onChange={(e) => set("keep_fps", e.target.checked)}
              />
              <span>{t(lang, "keepFps")}</span>
            </label>

            <label className="toggle-item">
              <input
                type="checkbox"
                checked={options.keep_audio}
                onChange={(e) => set("keep_audio", e.target.checked)}
              />
              <span>{t(lang, "keepAudio")}</span>
            </label>
          </>
        )}
      </div>

      {mode === "studio" && isVideoTarget && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "1fr 110px",
            gap: 10,
            marginTop: 4,
          }}
        >
          <div className="field-row">
            <label className="field-label" htmlFor="video-encoder">
              <span>{t(lang, "videoCodec")}</span>
            </label>
            <select
              id="video-encoder"
              value={options.video_encoder}
              onChange={(e) => set("video_encoder", e.target.value as VideoEncoderType)}
            >
              <option value="libx264">H.264 (x264 / NVENC)</option>
              <option value="libx265">H.265 (HEVC)</option>
              <option value="libvpx-vp9">VP9 (WebM/MP4)</option>
            </select>
          </div>
          <div className="field-row">
            <label className="field-label" htmlFor="video-crf">
              <span>{t(lang, "videoQuality")}</span>
            </label>
            <input
              id="video-crf"
              type="number"
              min={0}
              max={51}
              value={options.video_quality}
              onChange={(e) =>
                set("video_quality", Math.max(0, Math.min(51, Number(e.target.value) || 0)))
              }
            />
          </div>
        </div>
      )}
    </div>
  );
};
