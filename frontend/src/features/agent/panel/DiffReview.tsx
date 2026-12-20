import {
  lazy,
  Suspense,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import { Button } from "../../../ui/Button";
import { InlineNotice } from "../../../ui/InlineNotice";
import { Modal } from "../../../ui/Modal";
import { LoadBoundary, supportsMonaco } from "../../editor/CodeEditor";
import type { PatchAnswer } from "../commands";
import { describeProblem } from "../errors";
import type { DiffView } from "../state/viewModel";
import { hunkHeader, splitPreview } from "./hunks";
import styles from "./DiffReview.module.css";

const MonacoDiff = lazy(() => import("./MonacoDiff"));

interface Props {
  diff: DiffView | undefined;
  open: boolean;
  onClose: () => void;
  onDecide: (answer: PatchAnswer) => Promise<void>;
}

/**
 * Review of a proposed patch, hunk by hunk. Every hunk starts accepted; the person unticks what to
 * leave out and applies the rest, or rejects the whole patch. Enter accepts the hunk in focus, Delete
 * rejects it, and Alt+F5 and Shift+Alt+F5 move to the next and the previous hunk.
 */
export function DiffReview({ diff, open, onClose, onDecide }: Props) {
  const [pending, setPending] = useState<"apply" | "reject" | null>(null);
  return (
    <Modal
      open={open}
      title="Review changes"
      description="Untick a hunk to leave it out. Apply sends the ticked hunks."
      onClose={onClose}
      busy={pending !== null}
    >
      {diff && (
        <ReviewBody
          // A new patch starts a fresh review: every hunk accepted, nothing pending.
          key={diff.patchId}
          diff={diff}
          pending={pending}
          setPending={setPending}
          onClose={onClose}
          onDecide={onDecide}
        />
      )}
    </Modal>
  );
}

function ReviewBody({
  diff,
  pending,
  setPending,
  onClose,
  onDecide,
}: {
  diff: DiffView;
  pending: "apply" | "reject" | null;
  setPending: (value: "apply" | "reject" | null) => void;
  onClose: () => void;
  onDecide: (answer: PatchAnswer) => Promise<void>;
}) {
  const hunks = useMemo(
    () =>
      diff.files.flatMap((file) =>
        (file.hunks ?? []).map((hunk) => ({ file, hunk })),
      ),
    [diff],
  );
  const [accepted, setAccepted] = useState<Set<string>>(
    () => new Set(hunks.map((h) => h.hunk.hunk_id)),
  );
  const [selected, setSelected] = useState<string | null>(
    hunks[0]?.hunk.hunk_id ?? null,
  );
  const [error, setError] = useState<string | null>(null);
  const boxes = useRef(new Map<string, HTMLInputElement>());

  const current = hunks.find((h) => h.hunk.hunk_id === selected);

  function setHunk(id: string, on: boolean) {
    setAccepted((before) => {
      const next = new Set(before);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  function setFile(path: string, on: boolean) {
    setAccepted((before) => {
      const next = new Set(before);
      for (const { file, hunk } of hunks) {
        if (file.path !== path) continue;
        if (on) next.add(hunk.hunk_id);
        else next.delete(hunk.hunk_id);
      }
      return next;
    });
  }

  function move(step: number) {
    const index = hunks.findIndex((h) => h.hunk.hunk_id === selected);
    const next = hunks[(index + step + hunks.length) % hunks.length];
    if (next) boxes.current.get(next.hunk.hunk_id)?.focus();
  }

  function onKeyDown(event: KeyboardEvent<HTMLElement>) {
    if (event.key === "F5" && event.altKey) {
      event.preventDefault();
      move(event.shiftKey ? -1 : 1);
    }
  }

  async function decide(answer: PatchAnswer, kind: "apply" | "reject") {
    setPending(kind);
    setError(null);
    try {
      await onDecide(answer);
      onClose();
    } catch (error) {
      setError(describeProblem(error).message);
    } finally {
      setPending(null);
    }
  }

  const total = hunks.length;
  const count = accepted.size;
  const preview = current ? splitPreview(current.hunk.preview ?? "") : null;
  const label = current ? `Changes in ${current.file.path}` : "Changes";

  return (
    <div className={styles.review} onKeyDown={onKeyDown}>
      <ul className={styles.files} aria-label="Files">
        {diff.files
          .filter((file) => (file.hunks ?? []).length > 0)
          .map((file) => {
            const ids = (file.hunks ?? []).map((h) => h.hunk_id);
            const on = ids.filter((id) => accepted.has(id)).length;
            return (
              <li key={file.path} className={styles.file}>
                <div className={styles.fileHeader}>
                  <code>{file.path}</code>
                  <span className={styles.header}>
                    {file.change}, {on} of {ids.length} applied
                  </span>
                  <Button
                    disabled={on === ids.length}
                    onClick={() => setFile(file.path, true)}
                  >
                    Accept {file.path}
                  </Button>
                  <Button
                    disabled={on === 0}
                    onClick={() => setFile(file.path, false)}
                  >
                    Leave out {file.path}
                  </Button>
                </div>
                <ul
                  className={styles.hunks}
                  aria-label={`Hunks in ${file.path}`}
                >
                  {(file.hunks ?? []).map((hunk) => (
                    <li
                      key={hunk.hunk_id}
                      className={styles.hunk}
                      data-selected={hunk.hunk_id === selected || undefined}
                    >
                      <label>
                        <input
                          type="checkbox"
                          ref={(el) => {
                            if (el) boxes.current.set(hunk.hunk_id, el);
                          }}
                          checked={accepted.has(hunk.hunk_id)}
                          onChange={(event) =>
                            setHunk(hunk.hunk_id, event.target.checked)
                          }
                          onFocus={() => setSelected(hunk.hunk_id)}
                          onKeyDown={(event) => {
                            if (event.key === "Enter") {
                              event.preventDefault();
                              setHunk(hunk.hunk_id, true);
                            } else if (
                              event.key === "Delete" ||
                              event.key === "Backspace"
                            ) {
                              event.preventDefault();
                              setHunk(hunk.hunk_id, false);
                            }
                          }}
                        />{" "}
                        Apply <code>{file.path}</code>{" "}
                        <span className={styles.header}>
                          {hunkHeader(hunk)}
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
              </li>
            );
          })}
      </ul>
      {current && preview && (
        <div className={styles.pane}>
          {supportsMonaco() ? (
            <LoadBoundary
              fallback={
                <PlainDiff label={label} preview={current.hunk.preview ?? ""} />
              }
            >
              <Suspense fallback={<p role="status">Loading diff…</p>}>
                <MonacoDiff
                  path={current.file.path}
                  original={preview.original}
                  modified={preview.modified}
                  oldStart={current.hunk.old_start}
                  newStart={current.hunk.new_start}
                  label={label}
                />
              </Suspense>
            </LoadBoundary>
          ) : (
            <PlainDiff label={label} preview={current.hunk.preview ?? ""} />
          )}
        </div>
      )}
      {error && <InlineNotice tone="danger">{error}</InlineNotice>}
      <div className={styles.footer}>
        <Button
          intent="primary"
          pending={pending === "apply"}
          disabled={pending !== null || count === 0}
          onClick={() =>
            decide(
              {
                decision: "apply",
                hunks: count === total ? undefined : [...accepted],
              },
              "apply",
            )
          }
        >
          Apply {count} of {total} {total === 1 ? "hunk" : "hunks"}
        </Button>
        <Button
          intent="danger"
          pending={pending === "reject"}
          disabled={pending !== null}
          onClick={() => decide({ decision: "reject" }, "reject")}
        >
          Reject all
        </Button>
        <Button disabled={pending !== null} onClick={onClose}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

function PlainDiff({ label, preview }: { label: string; preview: string }) {
  return (
    <pre className={styles.plain} role="region" aria-label={label} tabIndex={0}>
      {preview}
    </pre>
  );
}
