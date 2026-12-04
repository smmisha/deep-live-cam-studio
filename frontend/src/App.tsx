import React, { useEffect, useState } from "react";
import { Activity, Film, Layers, Video } from "lucide-react";
import { fetchHealth } from "./api";
import { DiagnosticsView } from "./components/DiagnosticsView";
import { LiveCamView } from "./components/LiveCamView";
import { StudioView } from "./components/StudioView";
import { t } from "./i18n";
import type {
  AppTab,
  HealthDiagnostics,
  Lang,
  MediaInfo,
  ProcessingOptions,
} from "./types";
import { DEFAULT_OPTIONS } from "./types";

export const App: React.FC = () => {
  const [tab, setTab] = useState<AppTab>("studio");
  const [lang, setLang] = useState<Lang>("ru");
  const [health, setHealth] = useState<HealthDiagnostics | null>(null);
  const [apiError, setApiError] = useState(false);

  const [sourceMedia, setSourceMedia] = useState<MediaInfo | null>(null);
  const [options, setOptions] = useState<ProcessingOptions>(DEFAULT_OPTIONS);

  useEffect(() => {
    fetchHealth()
      .then((diag) => {
        setHealth(diag);
        setApiError(false);
        if (diag.virtual_camera?.driver_available) {
          setOptions((prev) => ({ ...prev, virtual_cam: true }));
        }
      })
      .catch(() => setApiError(true));
  }, []);

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">
            <Layers size={16} />
          </div>
          <span>{t(lang, "appTitle")}</span>
        </div>

        <nav className="nav-tabs" aria-label="Workspace mode">
          <button
            type="button"
            className={`nav-tab ${tab === "studio" ? "active" : ""}`}
            onClick={() => setTab("studio")}
          >
            <Film size={14} />
            <span>{t(lang, "tabStudio")}</span>
          </button>
          <button
            type="button"
            className={`nav-tab ${tab === "live" ? "active" : ""}`}
            onClick={() => setTab("live")}
          >
            <Video size={14} />
            <span>{t(lang, "tabLive")}</span>
          </button>
          <button
            type="button"
            className={`nav-tab ${tab === "diagnostics" ? "active" : ""}`}
            onClick={() => setTab("diagnostics")}
          >
            <Activity size={14} />
            <span>{t(lang, "tabDiagnostics")}</span>
          </button>
        </nav>

        <div className="topbar-right">
          <span className={`status-pill ${apiError ? "err" : health ? "ok" : ""}`}>
            <span className="dot" />
            <span>
              {apiError
                ? "API Offline"
                : health
                  ? health.accelerator
                  : "Connecting..."}
            </span>
          </span>
          <button
            type="button"
            className="lang-btn"
            onClick={() => setLang(lang === "ru" ? "en" : "ru")}
          >
            {lang.toUpperCase()}
          </button>
        </div>
      </header>

      <main className="workspace">
        <div style={{ display: tab === "studio" ? "block" : "none" }}>
          <StudioView
            lang={lang}
            sourceMedia={sourceMedia}
            onSourceChange={setSourceMedia}
            options={options}
            onOptionsChange={setOptions}
          />
        </div>
        {tab === "live" && (
          <LiveCamView
            lang={lang}
            sourceMedia={sourceMedia}
            onSourceChange={setSourceMedia}
            options={options}
            onOptionsChange={setOptions}
            cameras={health?.cameras ?? []}
          />
        )}
        {tab === "diagnostics" && <DiagnosticsView lang={lang} health={health} />}
      </main>
    </div>
  );
};

export default App;
