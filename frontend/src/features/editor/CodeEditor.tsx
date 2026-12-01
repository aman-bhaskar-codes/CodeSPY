import { Component, lazy, Suspense, type ReactNode } from "react";
import type { EvidenceMarker } from "../source/evidenceMarkers";
import { SourceTable } from "../source/SourceTable";

const MonacoView = lazy(() => import("./MonacoView"));

interface Props {
  path: string;
  text: string;
  /** Scroll to this 1-based line when `seq` changes. */
  reveal?: { line: number; seq: number } | null;
  /** Claims the agent made about places in this file. */
  markers?: readonly EvidenceMarker[];
}

/** Monaco needs Web Workers; without them (or if it fails to load) the file is shown as plain lines. */
export function supportsMonaco(): boolean {
  return typeof Worker !== "undefined" && typeof window !== "undefined";
}

export class LoadBoundary extends Component<
  { fallback: ReactNode; children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

/** A file's text in Monaco, read-only, loaded on first use so the editor is never in the first bundle. */
export function CodeEditor({ path, text, reveal, markers = [] }: Props) {
  const plain = (
    <SourceTable path={path} text={text} reveal={reveal} markers={markers} />
  );
  if (!supportsMonaco()) return plain;
  return (
    <LoadBoundary fallback={plain}>
      <Suspense fallback={<p role="status">Loading editor…</p>}>
        <MonacoView
          path={path}
          text={text}
          label={`Source of ${path}`}
          reveal={reveal}
          markers={markers}
        />
      </Suspense>
    </LoadBoundary>
  );
}
