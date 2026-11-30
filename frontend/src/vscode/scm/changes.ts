import type { FsChange } from "../providers/fsApi";

export type ChangeKind = "added" | "modified" | "deleted";

export interface ChangeRow {
  path: string;
  kind: ChangeKind;
  label: string;
  tooltip: string;
}

const KIND: Record<FsChange["status"], ChangeKind> = {
  A: "added",
  M: "modified",
  D: "deleted",
};
const WORDS: Record<ChangeKind, string> = {
  added: "Added",
  modified: "Modified",
  deleted: "Deleted",
};

/** Changed files as Source Control rows: modified, then added, then deleted, each by path. */
export function changeRows(changes: readonly FsChange[]): ChangeRow[] {
  const order: ChangeKind[] = ["modified", "added", "deleted"];
  return changes
    .map((c) => ({
      path: c.path,
      kind: KIND[c.status],
      label: c.path.split("/").pop() ?? c.path,
      tooltip: `${WORDS[KIND[c.status]]} since the session started`,
    }))
    .sort(
      (a, b) =>
        order.indexOf(a.kind) - order.indexOf(b.kind) ||
        (a.path < b.path ? -1 : 1),
    );
}

/** Runs `refresh` at most once per quiet period, however many times it is asked. */
export function debounced(
  refresh: () => void,
  delayMs: number,
  setTimer: (fn: () => void, ms: number) => unknown = (fn, ms) =>
    setTimeout(fn, ms),
  clearTimer: (h: unknown) => void = (h) =>
    clearTimeout(h as ReturnType<typeof setTimeout>),
): () => void {
  let handle: unknown = null;
  return () => {
    if (handle !== null) clearTimer(handle);
    handle = setTimer(() => {
      handle = null;
      refresh();
    }, delayMs);
  };
}
