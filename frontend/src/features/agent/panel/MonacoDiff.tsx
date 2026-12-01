import { DiffEditor } from "@monaco-editor/react";
import { languageForPath } from "../../editor/languages";
import { setupMonaco, THEME } from "../../editor/monacoSetup";
import styles from "./DiffReview.module.css";

export interface MonacoDiffProps {
  path: string;
  original: string;
  modified: string;
  oldStart: number;
  newStart: number;
  label: string;
}

setupMonaco();

/** Monaco's diff editor over one hunk, read-only; line numbers continue from the hunk's place in the file. */
export default function MonacoDiff({
  path,
  original,
  modified,
  oldStart,
  newStart,
  label,
}: MonacoDiffProps) {
  return (
    <div className={styles.diff} role="region" aria-label={label}>
      <DiffEditor
        original={original}
        modified={modified}
        originalModelPath={`inmemory://diff/original/${path}`}
        modifiedModelPath={`inmemory://diff/modified/${path}`}
        language={languageForPath(path)}
        theme={THEME}
        // Closing the dialog unmounts the editor; letting the wrapper dispose the models first makes
        // the widget throw. The models are small and reused by path, so they are kept.
        keepCurrentOriginalModel
        keepCurrentModifiedModel
        loading={<p role="status">Loading diff…</p>}
        onMount={(editor) => {
          // Each side is its own editor with its own input, so each needs its own accessible name.
          editor.getOriginalEditor().updateOptions({
            ariaLabel: `${label}, before`,
            lineNumbers: (n) => String(n + oldStart - 1),
          });
          editor.getModifiedEditor().updateOptions({
            ariaLabel: `${label}, after`,
            lineNumbers: (n) => String(n + newStart - 1),
          });
        }}
        options={{
          readOnly: true,
          domReadOnly: true,
          ariaLabel: label,
          renderSideBySide: false,
          minimap: { enabled: false },
          scrollBeyondLastLine: false,
          automaticLayout: true,
          fontFamily: "var(--cs-mono)",
          fontSize: 12,
          lineHeight: 18,
          contextmenu: false,
        }}
      />
    </div>
  );
}
