import Editor from "@monaco-editor/react";
import { languageForPath } from "../../editor/languages";
import { setupMonaco, THEME } from "../../editor/monacoSetup";
import styles from "./Files.module.css";

export interface MonacoEditableProps {
  path: string;
  value: string;
  label: string;
  onChange: (value: string) => void;
  onSave: () => void;
}

setupMonaco();

/** Monaco over one workspace file, editable. Loaded on first use, like the read-only editor. */
export default function MonacoEditable({
  path,
  value,
  label,
  onChange,
  onSave,
}: MonacoEditableProps) {
  return (
    <div className={styles.frame} role="region" aria-label={label}>
      <Editor
        path={`inmemory://workspace/${path}`}
        value={value}
        language={languageForPath(path)}
        theme={THEME}
        loading={<p role="status">Loading editor…</p>}
        keepCurrentModel
        onChange={(next) => onChange(next ?? "")}
        onMount={(editor, monaco) => {
          // Ctrl or Cmd with S saves, as in any editor.
          editor.addCommand(
            monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS,
            onSave,
          );
        }}
        options={{
          ariaLabel: label,
          minimap: { enabled: false },
          scrollBeyondLastLine: false,
          automaticLayout: true,
          fontFamily: "var(--cs-mono)",
          fontSize: 12,
          lineHeight: 18,
          renderWhitespace: "none",
          wordWrap: "off",
          contextmenu: false,
          accessibilitySupport: "auto",
        }}
      />
    </div>
  );
}
