import { useState } from "react";
import { Button } from "../../../ui/Button";
import { InlineNotice } from "../../../ui/InlineNotice";
import { Modal } from "../../../ui/Modal";
import { StatusBadge } from "../../../ui/StatusBadge";
import type { AgentCommands, RestoreScope } from "../commands";
import { describeProblem } from "../errors";
import type { AgentViewModel, CheckpointView } from "../state/viewModel";
import styles from "./AgentPanel.module.css";

const SCOPES: { value: RestoreScope; label: string; hint: string }[] = [
  {
    value: "files",
    label: "Files",
    hint: "Put the workspace files back as they were. The conversation stays.",
  },
  {
    value: "conversation",
    label: "Conversation",
    hint: "Forget what the agent said and did after this point. The files stay.",
  },
  {
    value: "both",
    label: "Both",
    hint: "Put the files back and forget the conversation after this point.",
  },
];

/** Paths changed by revisions after the checkpoint, each once, in the order they first changed. */
export function changedSince(
  view: AgentViewModel,
  checkpoint: CheckpointView,
): string[] {
  const paths: string[] = [];
  for (const revision of view.revisions)
    if (revision.revision > checkpoint.revision)
      for (const path of revision.changedPaths)
        if (!paths.includes(path)) paths.push(path);
  return paths;
}

interface Props {
  checkpoint: CheckpointView;
  view: AgentViewModel;
  sessionId: string;
  commands: AgentCommands;
}

/** A restore point in the timeline: compare it with now, or go back to it. */
export function CheckpointCard({
  checkpoint,
  view,
  sessionId,
  commands,
}: Props) {
  const [dialog, setDialog] = useState<"compare" | "restore" | null>(null);
  const [scope, setScope] = useState<RestoreScope>("files");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const idle = view.status === "idle" || view.status === "interrupted";
  const changed = changedSince(view, checkpoint);

  async function restore() {
    setPending(true);
    setError(null);
    try {
      await commands.restoreCheckpoint(sessionId, checkpoint.id, scope);
      setDialog(null);
    } catch (caught) {
      setError(describeProblem(caught).message);
    } finally {
      setPending(false);
    }
  }

  return (
    <article
      className={`${styles.card} ${styles.checkpoint}`}
      aria-label={`Checkpoint: ${checkpoint.label || checkpoint.id}`}
    >
      <div className={styles.cardHead}>
        <strong>Checkpoint</strong>{" "}
        <StatusBadge>revision {checkpoint.revision}</StatusBadge>
        {checkpoint.restored && (
          <StatusBadge tone="warning">
            restored: {checkpoint.restored}
          </StatusBadge>
        )}
      </div>
      {checkpoint.label && <p>{checkpoint.label}</p>}
      <div className={styles.actions}>
        <Button onClick={() => setDialog("compare")}>Compare</Button>
        <Button
          onClick={() => setDialog("restore")}
          disabled={!idle}
          title={
            idle ? undefined : "Stop the agent or wait for it to finish first."
          }
        >
          Restore…
        </Button>
      </div>
      <Modal
        open={dialog === "compare"}
        title="Changes since this checkpoint"
        description={`Compared with workspace revision ${checkpoint.revision}.`}
        onClose={() => setDialog(null)}
      >
        {changed.length === 0 ? (
          <p>No files have changed since this checkpoint.</p>
        ) : (
          <ul aria-label="Files changed since the checkpoint">
            {changed.map((path) => (
              <li key={path}>
                <code>{path}</code>
              </li>
            ))}
          </ul>
        )}
        <div className={styles.actions}>
          <Button onClick={() => setDialog(null)}>Close</Button>
        </div>
      </Modal>
      <Modal
        open={dialog === "restore"}
        title="Restore this checkpoint"
        description="Choose what to put back. This cannot be undone, except by restoring a later checkpoint."
        onClose={() => setDialog(null)}
        busy={pending}
      >
        <fieldset className={styles.scopes}>
          <legend>What to restore</legend>
          {SCOPES.map((option) => (
            <label key={option.value}>
              <input
                type="radio"
                name={`restore-${checkpoint.id}`}
                value={option.value}
                checked={scope === option.value}
                onChange={() => setScope(option.value)}
              />{" "}
              <strong>{option.label}</strong>
              <span className={styles.muted}> {option.hint}</span>
            </label>
          ))}
        </fieldset>
        {error && <InlineNotice tone="danger">{error}</InlineNotice>}
        <div className={styles.actions}>
          <Button intent="danger" pending={pending} onClick={restore}>
            Restore {scope === "both" ? "files and conversation" : scope}
          </Button>
          <Button disabled={pending} onClick={() => setDialog(null)}>
            Cancel
          </Button>
        </div>
      </Modal>
    </article>
  );
}
