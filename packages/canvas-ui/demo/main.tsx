// SPDX-License-Identifier: AGPL-3.0-or-later
import { StrictMode, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { ProjectCanvas } from "../src";
import "../src/styles.css";
import "../tokens.css";
import { demoAssetUrl } from "./exampleView";
import { FakeCanvasApi } from "./FakeCanvasApi";

function Demo() {
  const api = useMemo(() => new FakeCanvasApi(), []);
  const [locale, setLocale] = useState<"es" | "en">("en");
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  document.documentElement.dataset.theme = theme;
  const [log, setLog] = useState("");

  return (
    <div className="flex h-screen flex-col" style={{ background: "var(--bg)", color: "var(--fg)" }}>
      <header
        className="flex items-center gap-3 border-b px-4 py-2 text-[12px]"
        style={{ borderColor: "var(--border)", fontFamily: "var(--font-mono)" }}
      >
        <strong>@lightwake/canvas-ui demo</strong>
        <button type="button" onClick={() => setLocale(locale === "es" ? "en" : "es")}>
          locale: {locale}
        </button>
        <button type="button" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>
          theme: {theme}
        </button>
        <span style={{ color: "var(--fg-muted)" }}>{log}</span>
      </header>
      <div className="min-h-0 flex-1">
        <ProjectCanvas
          api={api}
          locale={locale}
          getAssetUrl={demoAssetUrl}
          onGenerateFrames={(codes) =>
            setLog(`host: confirm cost dialog for frames ${codes.join(", ")}`)
          }
          onDropFiles={(files, pos) =>
            setLog(
              `host: ${files.length} file(s) dropped at ${Math.round(pos.x)},${Math.round(pos.y)}`,
            )
          }
          onConvertNoteToShot={(id) => setLog(`host: convert note ${id} to shot`)}
          onNewShot={(pos) => setLog(`host: new shot at ${Math.round(pos.x)},${Math.round(pos.y)}`)}
          onShowMap={(codes) => setLog(`host: map for ${codes.join(", ")}`)}
          onOrderBySun={(codes) => setLog(`host: order by sun ${codes.join(", ")}`)}
          onGuideWithThese={(codes) => setLog(`host: guide with ${codes.join(", ")}`)}
        />
      </div>
    </div>
  );
}

const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <Demo />
    </StrictMode>,
  );
}
