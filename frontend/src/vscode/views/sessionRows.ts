import type { SessionSummary } from "../../features/agent/commands";
import { summariseBrowserCheck } from "../../features/agent/panel/describe";

export interface SessionRow {
  id: string;
  title: string;
  /** "Needs approval" outranks the other states; it is what a person is being waited on for. */
  badge: "needs approval" | "running" | "idle" | "stopped" | "failed";
  detail: string;
  /** Where the manager lists it: what needs the person, what is working, what is over. */
  group: GroupKey;
  /** The start of the agent's latest reply, one line. */
  lastMessage: string;
  waiting: WaitingRow | null;
  /** Present only when the server named the repository and snapshot, which opening needs. */
  target: {
    sessionId: string;
    repositoryId: string;
    snapshotId: string;
  } | null;
}

export type GroupKey = "needs you" | "running" | "finished";

export interface WaitingRow {
  approvalId: string;
  title: string;
  /** Plain steps when the request is a browser check; otherwise the request as the server worded it. */
  steps: string[] | null;
  detail: string;
  /** Only a low-risk tool call may be answered from the list; anything else is opened and read first. */
  inline: boolean;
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
      group: groupOf(s.status),
      lastMessage: s.last_message ?? "",
      waiting: waitingOf(s),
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

function groupOf(status: string): GroupKey {
  if (status === "waiting_approval") return "needs you";
  return status === "running" ? "running" : "finished";
}

function waitingOf(s: SessionSummary): WaitingRow | null {
  const w = s.waiting;
  if (!w || s.status !== "waiting_approval") return null;
  const detail = w.detail ?? "";
  return {
    approvalId: w.approval_id,
    title: w.title,
    steps: summariseBrowserCheck(detail)?.steps ?? null,
    detail,
    inline: w.kind === "tool_call" && w.risk === "low",
  };
}

const GROUP_ORDER: GroupKey[] = ["needs you", "running", "finished"];

/** The rows in the manager's sections; an empty section is left out. */
export function groupRows(
  rows: readonly SessionRow[],
): { key: GroupKey; rows: SessionRow[] }[] {
  return GROUP_ORDER.map((key) => ({
    key,
    rows: rows.filter((row) => row.group === key),
  })).filter((group) => group.rows.length > 0);
}
