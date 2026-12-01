import Editor, { type OnMount } from "@monaco-editor/react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { EvidenceMarker } from "../source/evidenceMarkers";
import { languageForPath } from "./languages";
import { setupMonaco, THEME } from "./monacoSetup";
import styles from "./CodeEditor.module.css";

export interface MonacoViewProps {
  path: string;
  text: string;
  label: string;
  reveal?: { line: number; seq: number } | null;
  markers?: readonly EvidenceMarker[];
}

// The loader must be configured before the first render, so the module imports and configures once.
setupMonaco();

/** Monaco in read-only mode over one file's text. Loaded lazily by `CodeEditor`, never in the first bundle. */
export default function MonacoView({
  path,
  text,
  label,
  reveal,
  markers = [],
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
  const decorations = useRef<ReturnType<
    Ed["createDecorationsCollection"]
  > | null>(null);
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    const editor = editorRef.current;
    if (!editor || !mounted) return;
    const lines = editor.getModel()?.getLineCount() ?? 0;
    const next = markers
      .filter((m) => m.line >= 1 && m.line <= lines)
      .map((m) => ({
        range: {
          startLineNumber: m.line,
          startColumn: 1,
          endLineNumber: m.line,
          endColumn: 1,
        },
        options: {
          glyphMarginClassName: `cs-claim-glyph cs-claim-glyph-${m.verdict}`,
          glyphMarginHoverMessage: {
            value: `Agent claim (${m.verdict}): ${m.text}`,
          },
        },
      }));
    if (decorations.current) decorations.current.set(next);
    else decorations.current = editor.createDecorationsCollection(next);
  }, [markers, mounted, text]);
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
          setMounted(true);
          if (reveal) showLine(editor, reveal.line);
        }}
        options={{
          readOnly: true,
          domReadOnly: true,
          ariaLabel: label,
          glyphMargin: true,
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
