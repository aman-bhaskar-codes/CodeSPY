import { lazy, Suspense, useId, type KeyboardEvent } from "react";
import { Button } from "../../../ui/Button";
import { InlineNotice } from "../../../ui/InlineNotice";
import { LoadBoundary, supportsMonaco } from "../../editor/CodeEditor";
import type { FileBuffer } from "./useFileBuffer";
import styles from "./Files.module.css";

const MonacoEditable = lazy(() => import("./MonacoEditable"));

interface Props {
  buffer: FileBuffer;
  /** Whether the agent can be asked to carry on from the person's version (it is not mid-turn). */
  canAskAgent: boolean;
  onAskAgent: () => Promise<void>;
  asked: boolean;
}

/** One file open for editing, with its save state, the agent-changed notice and the conflict view. */
export function FileEditor({ buffer, canAskAgent, onAskAgent, asked }: Props) {
  const labelId = useId();
  const label = `Editing ${buffer.path}`;

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      void buffer.save();
    }
  }

  if (buffer.phase === "loading")
    return <p role="status">Loading {buffer.path}…</p>;
  if (buffer.phase === "failed")
    return <InlineNotice tone="danger">{buffer.problem}</InlineNotice>;

  if (buffer.phase === "conflict" && buffer.conflict) {
    const { theirs, author } = buffer.conflict;
    const who =
      author === "agent" ? "the agent" : author === "user" ? "you" : "someone";
    return (
      <section aria-label="Resolve the conflict" className={styles.conflict}>
        <InlineNotice tone="danger">
          <strong>{buffer.path}</strong> changed in the workspace while you were
          editing it (by {who}). Nothing has been overwritten.
        </InlineNotice>
        <div className={styles.threeWay}>
          <div>
            <h3 id={`${labelId}-base`}>Base (what you started from)</h3>
            <pre aria-labelledby={`${labelId}-base`} tabIndex={0}>
              {buffer.base?.content}
            </pre>
          </div>
          <div>
            <h3 id={`${labelId}-yours`}>Yours</h3>
            <pre aria-labelledby={`${labelId}-yours`} tabIndex={0}>
              {buffer.text}
            </pre>
          </div>
          <div>
            <h3 id={`${labelId}-theirs`}>In the workspace now</h3>
            <pre aria-labelledby={`${labelId}-theirs`} tabIndex={0}>
              {theirs.content}
            </pre>
          </div>
        </div>
        <div className={styles.actions}>
          <Button intent="primary" onClick={() => void buffer.keepMine()}>
            Keep mine
          </Button>
          <Button onClick={buffer.takeTheirs}>Take theirs</Button>
          <Button
            onClick={() => void onAskAgent()}
            disabled={!canAskAgent || asked}
            title={
              canAskAgent
                ? undefined
                : "The agent is working. Stop it or wait for it to finish."
            }
          >
            {asked ? "Asked the agent" : "Ask agent to rebase"}
          </Button>
        </div>
        <p className={styles.muted}>
          Keep mine saves your text over the version above. Ask agent to rebase
          tells the agent what you changed so it carries on from your version.
        </p>
        {buffer.problem && (
          <InlineNotice tone="danger">{buffer.problem}</InlineNotice>
        )}
      </section>
    );
  }

  return (
    <div className={styles.editor}>
      {buffer.agentChange !== null && (
        <InlineNotice>
          The agent changed this file (revision {buffer.agentChange}) while you
          have unsaved edits.{" "}
          <Button onClick={() => void buffer.reload()}>Reload</Button>{" "}
          <Button onClick={() => void buffer.compare()}>Compare</Button>
        </InlineNotice>
      )}
      {buffer.problem && (
        <InlineNotice tone="danger">{buffer.problem}</InlineNotice>
      )}
      {supportsMonaco() ? (
        <LoadBoundary
          fallback={
            <PlainEditor buffer={buffer} label={label} onKeyDown={onKeyDown} />
          }
        >
          <Suspense fallback={<p role="status">Loading editor…</p>}>
            <MonacoEditable
              path={buffer.path}
              value={buffer.text}
              label={label}
              onChange={buffer.setText}
              onSave={() => void buffer.save()}
            />
          </Suspense>
        </LoadBoundary>
      ) : (
        <PlainEditor buffer={buffer} label={label} onKeyDown={onKeyDown} />
      )}
      <div className={styles.actions}>
        <Button
          intent="primary"
          pending={buffer.phase === "saving"}
          disabled={!buffer.dirty || buffer.phase === "saving"}
          onClick={() => void buffer.save()}
        >
          Save
        </Button>
        <span role="status" className={styles.muted}>
          {buffer.dirty ? "Unsaved changes" : (buffer.note ?? "No changes")}
        </span>
      </div>
    </div>
  );
}

function PlainEditor({
  buffer,
  label,
  onKeyDown,
}: {
  buffer: FileBuffer;
  label: string;
  onKeyDown: (event: KeyboardEvent<HTMLTextAreaElement>) => void;
}) {
  return (
    <textarea
      className={styles.plain}
      aria-label={label}
      value={buffer.text}
      spellCheck={false}
      onChange={(event) => buffer.setText(event.target.value)}
      onKeyDown={onKeyDown}
    />
  );
}
