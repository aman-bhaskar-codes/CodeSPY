import Editor, { type OnMount } from "@monaco-editor/react";
import { useCallback, useEffect, useRef } from "react";
import { languageForPath } from "./languages";
import { setupMonaco, THEME } from "./monacoSetup";
import styles from "./CodeEditor.module.css";

export interface MonacoViewProps {
  path: string;
  text: string;
  label: string;
  reveal?: { line: number; seq: number } | null;
}

// The loader must be configured before the first render, so the module imports and configures once.
setupMonaco();

/** Monaco in read-only mode over one file's text. Loaded lazily by `CodeEditor`, never in the first bundle. */
export default function MonacoView({
  path,
  text,
  label,
  reveal,
}: MonacoViewProps) {
  type Ed = Parameters<OnMount>[0];
  const editorRef = useRef<Ed | null>(null);
  const showLine = useCallback((editor: Ed, line: number) => {
    const target = Math.min(line, editor.getModel()?.getLineCount() ?? line);
    editor.revealLineInCenter(target);
    editor.setPosition({ lineNumber: target, column: 1 });
    editor.focus();
  }, []);
  useEffect(() => {
    if (reveal && editorRef.current) showLine(editorRef.current, reveal.line);
  }, [reveal, showLine]);
  return (
    <div className={styles.frame} role="region" aria-label={label}>
      <Editor
        path={`inmemory://source/${path}`}
        value={text}
        language={languageForPath(path)}
        theme={THEME}
        loading={<p role="status">Loading editor…</p>}
        onMount={(editor) => {
          editorRef.current = editor;
          if (reveal) showLine(editor, reveal.line);
        }}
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
