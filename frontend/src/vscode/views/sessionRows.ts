import type { SessionSummary } from "../../features/agent/commands";

export interface SessionRow {
  id: string;
  title: string;
  /** "Needs approval" outranks the other states; it is what a person is being waited on for. */
  badge: "needs approval" | "running" | "idle" | "stopped" | "failed";
  detail: string;
  /** Present only when the server named the repository and snapshot, which opening needs. */
  target: {
    sessionId: string;
    repositoryId: string;
    snapshotId: string;
  } | null;
}

const BADGES: Record<string, SessionRow["badge"]> = {
  waiting_approval: "needs approval",
  running: "running",
  idle: "idle",
  interrupted: "stopped",
  completed: "stopped",
  cancelled: "stopped",
  failed: "failed",
};

export function dollars(micros: number): string {
  return `$${(micros / 1_000_000).toFixed(2)}`;
}

/** How long ago, in the words an Explorer-like list uses. */
export function ago(iso: string, now: number): string {
  const seconds = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (Number.isNaN(seconds)) return "";
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  return `${Math.floor(seconds / 86400)} d ago`;
}

/** Sessions as list rows: sessions waiting on the person first, then the rest newest first. */
export function toRows(
  items: readonly SessionSummary[],
  now: number,
): SessionRow[] {
  const rows = items.map((s) => ({
    row: {
      id: s.id,
      title: s.title.trim() || `Session ${s.id.slice(0, 8)}`,
      badge: BADGES[s.status] ?? "idle",
      detail: `${s.mode === "act" ? "Act" : "Plan"} · ${dollars(s.cost_micros_settled)} · ${ago(s.updated_at, now)}`,
      target:
        s.repository_id && s.snapshot_id
          ? {
              sessionId: s.id,
              repositoryId: s.repository_id,
              snapshotId: s.snapshot_id,
            }
          : null,
    } satisfies SessionRow,
    updated: Date.parse(s.updated_at) || 0,
  }));
  rows.sort(
    (a, b) =>
      Number(b.row.badge === "needs approval") -
        Number(a.row.badge === "needs approval") || b.updated - a.updated,
  );
  return rows.map((r) => r.row);
}
