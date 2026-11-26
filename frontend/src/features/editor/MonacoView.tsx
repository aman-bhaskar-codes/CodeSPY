import Editor from "@monaco-editor/react";
import { languageForPath } from "./languages";
import { setupMonaco, THEME } from "./monacoSetup";
import styles from "./CodeEditor.module.css";

export interface MonacoViewProps {
  path: string;
  text: string;
  label: string;
}

// The loader must be configured before the first render, so the module imports and configures once.
setupMonaco();

/** Monaco in read-only mode over one file's text. Loaded lazily by `CodeEditor`, never in the first bundle. */
export default function MonacoView({ path, text, label }: MonacoViewProps) {
  return (
    <div className={styles.frame} role="region" aria-label={label}>
      <Editor
        path={`inmemory://source/${path}`}
        value={text}
        language={languageForPath(path)}
        theme={THEME}
        loading={<p role="status">Loading editor…</p>}
        options={{
          readOnly: true,
          domReadOnly: true,
          ariaLabel: label,
          minimap: { enabled: false },
          scrollBeyondLastLine: false,
          automaticLayout: true,
          fontFamily: "var(--cs-mono)",
          fontSize: 12,
          lineHeight: 18,
          renderWhitespace: "none",
          wordWrap: "off",
          stickyScroll: { enabled: false },
          contextmenu: false,
          accessibilitySupport: "auto",
        }}
      />
    </div>
  );
}
