import type { AgentProblem } from "../../features/agent/problems";

export type Severity = "error" | "warning";

export interface DiagnosticItem {
  message: string;
  /** One-based; absent means the whole file. */
  line?: number;
  severity: Severity;
  code: AgentProblem["kind"];
}

export interface DiagnosticGroup {
  /** Workspace-relative path; ``null`` is for problems that name no file. */
  path: string | null;
  items: DiagnosticItem[];
}

const SEVERITY: Record<AgentProblem["kind"], Severity> = {
  test: "error",
  error: "error",
  conflict: "error",
  claim: "warning",
  tool: "warning",
};

/** A path as the workspace names it: no leading `./` or slash. ``null`` when it is not a usable relative path. */
export function workspacePath(raw: string | undefined): string | null {
  if (!raw) return null;
  const path = raw.replace(/^\.\//, "").replace(/^\/+/, "");
  if (!path || path.split("/").some((p) => p === ".." || p === "")) return null;
  return path;
}

/** The agent's problems as diagnostics grouped by file, in a stable order (files by path, the file-less group last). */
export function toDiagnosticGroups(
  problems: readonly AgentProblem[],
): DiagnosticGroup[] {
  const groups = new Map<string | null, DiagnosticItem[]>();
  for (const p of problems) {
    const path = workspacePath(p.path);
    const items = groups.get(path) ?? [];
    items.push({
      message: p.message,
      line: path && p.line && p.line > 0 ? p.line : undefined,
      severity: SEVERITY[p.kind],
      code: p.kind,
    });
    groups.set(path, items);
  }
  return [...groups.entries()]
    .map(([path, items]) => ({ path, items }))
    .sort((a, b) =>
      a.path === null ? 1 : b.path === null ? -1 : a.path < b.path ? -1 : 1,
    );
}

/** Changes only when the set of problems does, so a stream of unrelated events does not rebuild the list. */
export function signature(groups: readonly DiagnosticGroup[]): string {
  return JSON.stringify(groups);
}
