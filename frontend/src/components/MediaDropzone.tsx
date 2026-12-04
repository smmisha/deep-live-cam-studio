import React, { useRef, useState } from "react";
import { Upload, X } from "lucide-react";
import type { MediaInfo } from "../types";

interface MediaDropzoneProps {
  title: string;
  emptyLabel: string;
  accept: string;
  media: MediaInfo | null;
  disabled?: boolean;
  onFileSelected: (file: File) => void;
  onClear?: () => void;
}

export const MediaDropzone: React.FC<MediaDropzoneProps> = ({
  title,
  emptyLabel,
  accept,
  media,
  disabled,
  onFileSelected,
  onClear,
}) => {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragOver, setDragOver] = useState(false);

  const handleFiles = (files: FileList | null) => {
    if (disabled || !files || files.length === 0) return;
    onFileSelected(files[0]);
  };

  return (
    <div className="media-card">
      <div className="field-label">
        <span>{title}</span>
        {media && onClear && (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            style={{ padding: "2px 6px" }}
            onClick={(e) => {
              e.stopPropagation();
              onClear();
            }}
            title="Clear"
          >
            <X size={12} />
          </button>
        )}
      </div>

      <div
        className={`dropzone ${dragOver ? "drag-over" : ""}`}
        onClick={() => !disabled && inputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          if (!disabled) setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          handleFiles(e.dataTransfer.files);
        }}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            if (!disabled) inputRef.current?.click();
          }
        }}
      >
        {media ? (
          <img src={media.thumbnail_url} alt={media.filename} />
        ) : (
          <div className="dropzone-empty">
            <Upload size={22} />
            <span>{emptyLabel}</span>
          </div>
        )}
        <input
          ref={inputRef}
          type="file"
          accept={accept}
          hidden
          disabled={disabled}
          onChange={(e) => {
            handleFiles(e.target.files);
            e.target.value = "";
          }}
        />
      </div>

      {media && (
        <div className="media-meta tabular" title={media.filename}>
          {media.filename} · {media.width}×{media.height}
          {media.kind === "video" && media.fps ? ` · ${media.fps}fps` : ""}
        </div>
      )}
    </div>
  );
};
