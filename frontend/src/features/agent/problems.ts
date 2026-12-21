import type { AgentViewModel } from "./state/viewModel";

export interface AgentProblem {
  id: string;
  kind: "test" | "claim" | "tool" | "error" | "conflict";
  /** One line, plain text. */
  message: string;
  path?: string;
  line?: number;
}

/** Tool outcomes worth a look. A denial is the person's own decision, so it is not one. */
const PROBLEM_TOOL_STATUSES: ReadonlySet<string> = new Set([
  "timed_out",
  "invalid",
  "unavailable",
  "outcome_unknown",
]);

/**
 * What in an agent session needs the person's attention, from what the session itself reported:
 * failing tests, claims the verifier contradicted, tools that failed, errors and edit conflicts.
 * Nothing here is guessed; an empty list means the session reported none of these.
 */
export function agentProblems(
  view: AgentViewModel | undefined,
): AgentProblem[] {
  if (!view) return [];
  const out: AgentProblem[] = [];
  // A run supersedes the earlier ones of the same runner: a failure that a later run no longer shows is fixed, not outstanding.
  const latest = new Map<string, (typeof view.tests)[string]>();
  for (const test of Object.values(view.tests)) latest.set(test.runner, test);
  for (const test of latest.values())
    for (const f of test.failures)
      out.push({
        id: `test:${test.toolCallId}:${f.file}:${f.line}:${f.name}`,
        kind: "test",
        message: `${test.runner}: ${f.name}${f.message ? ` — ${f.message}` : ""}`,
        path: f.file ?? undefined,
        line: f.line ?? undefined,
      });
  for (const claim of Object.values(view.claims))
    if (claim.verifier === "contradicted") {
      const source = claim.provenance?.find((p) => p.kind === "source_range");
      out.push({
        id: `claim:${claim.claim_id}`,
        kind: "claim",
        message: `Contradicted claim: ${claim.text}`,
        path: source && "path" in source ? source.path : undefined,
        line: source && "start_line" in source ? source.start_line : undefined,
      });
    }
  // As with a test runner, the latest run of a tool is what counts: a failure that a later call of the same tool no longer shows (a retry, or a re-check after a fix) is not outstanding.
  const tools = Object.values(view.tools);
  const lastOk = new Map<string, number>();
  tools.forEach((tool, index) => {
    if (tool.status === "ok") lastOk.set(tool.tool, index);
  });
  tools.forEach((tool, index) => {
    if (
      PROBLEM_TOOL_STATUSES.has(tool.status) &&
      (lastOk.get(tool.tool) ?? -1) < index
    )
      out.push({
        id: `tool:${tool.id}`,
        kind: "tool",
        message: `${tool.tool} ${tool.status.replaceAll("_", " ")}${tool.summary ? `: ${tool.summary}` : ""}`,
      });
  });
  for (const error of view.errors)
    out.push({
      id: `error:${error.seq}`,
      kind: "error",
      message: error.message,
    });
  for (const [i, conflict] of view.conflicts.entries())
    out.push({
      id: `conflict:${i}`,
      kind: "conflict",
      message: `Edit conflict in ${conflict.path}`,
      path: conflict.path,
    });
  return out;
}
