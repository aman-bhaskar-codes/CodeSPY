import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { InlineNotice } from "../../ui/InlineNotice";
import { StatusBadge } from "../../ui/StatusBadge";
import { CodeEditor } from "../editor/CodeEditor";
import { Button } from "../../ui/Button";
import { useEvidenceMarkers } from "./evidenceMarkers";
import { TAB_TYPE } from "./dragTypes";
import { useOpenFiles, type Group } from "./useOpenFiles";
import styles from "./SourceEditor.module.css";

interface Props {
  repositoryId: string;
  snapshotId: string;
}

/** The open files, in one group or two side by side (Ctrl+Backslash splits). */
export function SourceEditor({ repositoryId, snapshotId }: Props) {
  const activeId = useOpenFiles((s) => s.activeId);
  const splitId = useOpenFiles((s) => s.splitId);
  const files = useOpenFiles((s) => s.files);
  const setFocus = useOpenFiles((s) => s.setFocus);
  const openInSplit = useOpenFiles((s) => s.openInSplit);
  const toggleSplit = useOpenFiles((s) => s.toggleSplit);
  const [dropping, setDropping] = useState(false);
  if (!activeId) {
    return (
      <p className="muted">
        Select a file in the explorer to read it here. Source is shown read-only
        and with sensitive values redacted.
      </p>
    );
  }
  const path = (id: string | null) => files.find((f) => f.fileId === id)?.path;
  return (
    <div
      className={splitId ? styles.groups : undefined}
      data-split={splitId ? "" : undefined}
      onDragOver={(event) => {
        if (!event.dataTransfer.types.includes(TAB_TYPE)) return;
        event.preventDefault();
        setDropping(true);
      }}
      onDragLeave={() => setDropping(false)}
      onDrop={(event) => {
        setDropping(false);
        const id = event.dataTransfer.getData(TAB_TYPE);
        if (!id) return;
        event.preventDefault();
        openInSplit(id);
      }}
      data-dropping={dropping ? "" : undefined}
    >
      <EditorGroup
        group={0}
        fileId={activeId}
        repositoryId={repositoryId}
        snapshotId={snapshotId}
        onFocus={() => setFocus(0)}
      />
      {splitId && (
        <section aria-label={`Split editor: ${path(splitId) ?? ""}`}>
          <p className={styles.splitBar}>
            <Button onClick={toggleSplit}>Close split editor</Button>
          </p>
          <EditorGroup
            group={1}
            fileId={splitId}
            repositoryId={repositoryId}
            snapshotId={snapshotId}
            onFocus={() => setFocus(1)}
          />
        </section>
      )}
    </div>
  );
}

/** Read-only view of one file through the redacted source-view contract: line numbers, no editing. The text is shown in Monaco where it can run, and as plain numbered lines elsewhere. */
function EditorGroup({
  repositoryId,
  snapshotId,
  fileId,
  group,
  onFocus,
}: Props & { fileId: string; group: Group; onFocus: () => void }) {
  const files = useOpenFiles((s) => s.files);
  const reveal = useOpenFiles((s) => s.reveal);
  const allMarkers = useEvidenceMarkers((s) => s.markers);
  const openAt = useOpenFiles((s) => s.open);
  const activeId = fileId;
  const active = files.find((f) => f.fileId === activeId);
  const view = useQuery({
    queryKey: ["source-editor", repositoryId, snapshotId, activeId],
    queryFn: ({ signal }) =>
      api.sourceView(
        repositoryId,
        snapshotId,
        activeId,
        { representation: "model_safe" },
        signal,
      ),
    retry: false,
  });
  const markers = allMarkers.filter((m) => m.path === active?.path);
  if (!active) return null;
  const data = view.data;
  return (
    <div className={styles.editor} onFocusCapture={onFocus}>
      <p className={styles.path}>
        <code>{active.path}</code>
        {data && (
          <>
            {" "}
            <StatusBadge>{data.representation}</StatusBadge>{" "}
            <span className="muted">
              policy {data.policy_version} · sha{" "}
              {data.content_sha256.slice(0, 12)}
            </span>
          </>
        )}
      </p>
      {markers.length > 0 && (
        <ul className={styles.notes} aria-label="Agent claims about this file">
          {markers.map((m) => (
            <li key={m.claimId}>
              line {m.line}, {m.verdict}:{" "}
              <button
                type="button"
                className={styles.note}
                onClick={() => openAt(active, m.line)}
              >
                {m.text}
              </button>
            </li>
          ))}
        </ul>
      )}
      {view.isLoading && <p role="status">Loading source…</p>}
      {view.isError && (
        <InlineNotice tone="danger">
          This file could not be read: {(view.error as Error).message}
        </InlineNotice>
      )}
      {data?.is_omitted && (
        <InlineNotice tone="info">
          This file is not shown ({data.omission_reason ?? "omitted by policy"}
          ).
        </InlineNotice>
      )}
      {data && !data.is_omitted && (
        <CodeEditor
          path={active.path}
          text={data.content_text ?? ""}
          reveal={
            reveal && reveal.fileId === active.fileId && reveal.group === group
              ? reveal
              : null
          }
          markers={markers}
        />
      )}
    </div>
  );
}
