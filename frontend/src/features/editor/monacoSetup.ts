import { loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor";
import CssWorker from "monaco-editor/language/css/css.worker.js?worker";
import HtmlWorker from "monaco-editor/language/html/html.worker.js?worker";
import JsonWorker from "monaco-editor/language/json/json.worker.js?worker";
import TsWorker from "monaco-editor/language/typescript/ts.worker.js?worker";
import EditorWorker from "monaco-editor/editor/editor.worker.js?worker";

export const THEME = "codespy";

/**
 * Monaco and its workers come from this bundle, never from a CDN: `loader.config({ monaco })` tells
 * `@monaco-editor/react` to use the imported module instead of fetching one, and the workers are
 * bundled by Vite so the page's `worker-src 'self'` policy holds.
 */
let ready = false;
export function setupMonaco(): typeof monaco {
  if (ready) return monaco;
  ready = true;
  self.MonacoEnvironment = {
    getWorker(_id: string, label: string): Worker {
      switch (label) {
        case "json":
          return new JsonWorker();
        case "css":
        case "scss":
        case "less":
          return new CssWorker();
        case "html":
        case "handlebars":
        case "razor":
          return new HtmlWorker();
        case "typescript":
        case "javascript":
          return new TsWorker();
        default:
          return new EditorWorker();
      }
    },
  };
  loader.config({ monaco });
  // Source is shown read-only, redacted and often partial, so language services would only draw
  // misleading error squiggles; syntax colouring needs no diagnostics.
  const quiet = {
    noSemanticValidation: true,
    noSyntaxValidation: true,
    noSuggestionDiagnostics: true,
  };
  monaco.typescript.typescriptDefaults.setDiagnosticsOptions(quiet);
  monaco.typescript.javascriptDefaults.setDiagnosticsOptions(quiet);
  monaco.json.jsonDefaults.setDiagnosticsOptions({ validate: false });
  monaco.css.cssDefaults.setOptions({ validate: false });
  monaco.css.scssDefaults.setOptions({ validate: false });
  monaco.css.lessDefaults.setOptions({ validate: false });
  monaco.editor.defineTheme(THEME, themeFromTokens());
  return monaco;
}

/**
 * Monaco only accepts `#rrggbb` (or `#rrggbbaa`). The design tokens may be written short (`#ccc`, which the
 * production build's CSS minifier produces), as `rgb(...)` or as a named colour, so they are turned into the
 * long form first; a value that is not a colour falls back.
 */
export function toHex(value: string, fallback: string): string {
  const text = value.trim();
  if (/^#[0-9a-f]{6}([0-9a-f]{2})?$/i.test(text)) return text;
  const short = /^#([0-9a-f])([0-9a-f])([0-9a-f])([0-9a-f])?$/i.exec(text);
  if (short)
    return (
      "#" +
      short
        .slice(1)
        .filter((digit) => digit !== undefined)
        .map((digit) => digit + digit)
        .join("")
    );
  const rgb = /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)/i.exec(text);
  if (rgb)
    return (
      "#" +
      rgb
        .slice(1, 4)
        .map((n) => Math.min(255, Number(n)).toString(16).padStart(2, "0"))
        .join("")
    );
  if (typeof document !== "undefined" && text) {
    // A named colour: let the browser say what it is.
    const probe = document.createElement("span");
    probe.style.color = text;
    if (probe.style.color) {
      document.body.appendChild(probe);
      const computed = getComputedStyle(probe).color;
      probe.remove();
      const named = /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)/i.exec(computed);
      if (named)
        return (
          "#" +
          named
            .slice(1, 4)
            .map((n) => Number(n).toString(16).padStart(2, "0"))
            .join("")
        );
    }
  }
  return fallback;
}

function token(name: string, fallback: string): string {
  if (typeof document === "undefined") return fallback;
  const value = getComputedStyle(document.documentElement)
    .getPropertyValue(name)
    .trim();
  return toHex(value, fallback);
}

/** The editor's colours come from the design tokens, so the editor follows the workbench theme. */
export function themeFromTokens(): monaco.editor.IStandaloneThemeData {
  return {
    base: "vs-dark",
    inherit: true,
    // The stock comment colour is 4.2:1 on the canvas; AA needs 4.5:1 (this one is about 6:1).
    rules: [
      { token: "comment", foreground: "7ca668" },
      // The stock keyword blue is 3.8:1 on the diff editor's green; this is 5.6:1 there.
      { token: "keyword", foreground: "80bdf0" },
    ],
    colors: {
      "editor.background": token("--cs-canvas", "#1e1e1e"),
      "editor.foreground": token("--cs-text", "#cccccc"),
      "editorLineNumber.foreground": token("--cs-muted", "#a0a0a0"),
      "editorLineNumber.activeForeground": token("--cs-text", "#cccccc"),
      "editorWidget.background": token("--cs-panel", "#252526"),
      "editorWidget.border": token("--cs-border", "#3c3c3c"),
      focusBorder: token("--cs-focus", "#4aa0ff"),
    },
  };
}
