import type { AgentViewModel } from "../../features/agent/state/viewModel";

export interface CheckpointEntry {
  handle: string;
  label: string;
  description: string;
  tooltip: string;
  timestamp: number;
  revision: number;
  /** Set when this revision is a restore point; entries without one are shown but cannot be restored. */
  checkpointId: string | null;
}

/** A path as the workspace names it: no leading slash. */
const clean = (path: string) => path.replace(/^\/+/, "");

/**
 * The changes to one file in a session, newest first: each revision that touched it, named by its checkpoint when it has one
 * (for example "After applying 2 hunks") or by who made it. `fallbackTime` stands in for revisions the server gave no time.
 */
export function entriesForFile(
  view: AgentViewModel | undefined,
  path: string,
  fallbackTime: number,
): CheckpointEntry[] {
  if (!view) return [];
  const wanted = clean(path);
  return view.revisions
    .filter((r) => r.changedPaths.some((p) => clean(p) === wanted))
    .map((r): CheckpointEntry => {
      // The revision event may name its checkpoint, or the checkpoint event that follows it may name the revision.
      const checkpoint =
        (r.checkpointId ? view.checkpoints[r.checkpointId] : undefined) ??
        Object.values(view.checkpoints).find((c) => c.revision === r.revision);
      const who = r.author === "agent" ? "Agent edit" : "Your save";
      const label = checkpoint?.label.trim() || who;
      return {
        handle: `r${r.revision}`,
        label,
        description: `revision ${r.revision}${checkpoint ? " · restore point" : ""}`,
        tooltip: `${who} (revision ${r.revision})${checkpoint ? `\nCheckpoint: ${checkpoint.label || checkpoint.id}` : ""}`,
        timestamp: r.at ?? fallbackTime,
        revision: r.revision,
        checkpointId: checkpoint?.id ?? null,
      };
    })
    .sort((a, b) => b.revision - a.revision);
}

/** Changes only when what the timeline shows does, so unrelated events do not refresh it. */
export function timelineSignature(view: AgentViewModel | undefined): string {
  if (!view) return "";
  return `${view.revisions.length}:${Object.keys(view.checkpoints).length}:${view.revisions.at(-1)?.revision ?? 0}`;
}
