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

function token(name: string, fallback: string): string {
  if (typeof document === "undefined") return fallback;
  const value = getComputedStyle(document.documentElement)
    .getPropertyValue(name)
    .trim();
  return value || fallback;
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
