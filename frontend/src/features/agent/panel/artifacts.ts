/** The task list and the walkthrough, worked out from what the session already recorded. Nothing here is stored. */
import type { AgentViewModel, ToolView } from "../state/viewModel";

export type TaskState = "todo" | "doing" | "done" | "failed" | "skipped";

export interface TaskItem {
  id: string;
  title: string;
  state: TaskState;
}

export interface TaskList {
  source: "plan" | "activity";
  items: TaskItem[];
}

const FRIENDLY: Record<string, string> = {
  read_file: "Read a file",
  list_files: "Look through the files",
  search: "Search the code",
  grep: "Search the code",
  git_status: "Check what changed",
  git_diff: "Look at the changes",
  run_tests: "Run the tests",
  run_command: "Run a command",
  load_skill: "Load a skill",
  start_full_stack_preview: "Start the app",
  start_static_preview: "Start the page",
  run_session_browser_actions: "Check the app in a browser",
  inspect_preview: "Look at the preview",
  web_search: "Search the web",
  web_fetch: "Read a web page",
  workbench_action: "Show something in the editor",
  propose_plan: "Write a plan",
};

function pathOf(tool: ToolView): string | null {
  const edit = /\d+ files? \(([^)]+)\)/.exec(tool.summary || tool.argsPreview);
  return edit?.[1] ?? null;
}

/** One line for a tool call, in words. */
export function toolTitle(tool: ToolView): string {
  if (tool.tool === "create_file") return `Create ${pathOf(tool) ?? "a file"}`;
  if (tool.tool === "apply_patch") return `Change ${pathOf(tool) ?? "a file"}`;
  if (tool.tool === "delete_file") return `Delete ${pathOf(tool) ?? "a file"}`;
  return FRIENDLY[tool.tool] ?? tool.tool.replaceAll("_", " ");
}

function toolState(tool: ToolView): TaskState {
  if (tool.status === "proposed" || tool.status === "running") return "doing";
  if (tool.status === "ok" || tool.status === "partial") return "done";
  return "failed";
}

/** The plan's steps when the agent wrote one, else the current turn's tool calls; null when there is nothing to show. */
export function taskList(view: AgentViewModel | undefined): TaskList | null {
  if (!view) return null;
  const planItem = [...view.timeline].reverse().find((i) => i.kind === "plan");
  const plan = planItem ? view.plans[planItem.id] : undefined;
  if (plan && plan.steps.length > 0) {
    return {
      source: "plan",
      items: plan.steps.map((step) => ({
        id: step.id,
        title: step.title,
        state:
          step.status === "completed"
            ? "done"
            : step.status === "in_progress"
              ? "doing"
              : step.status === "skipped"
                ? "skipped"
                : "todo",
      })),
    };
  }
  const items: TaskItem[] = [];
  for (const entry of view.timeline) {
    if (entry.kind !== "tool" || entry.turn !== view.turn) continue;
    const tool = view.tools[entry.id];
    if (!tool || tool.tool === "load_skill" || tool.tool === "workbench_action")
      continue;
    items.push({ id: tool.id, title: toolTitle(tool), state: toolState(tool) });
  }
  const failing = new Set(
    Object.values(view.tests)
      .filter((t) => t.turn === view.turn && t.failed > 0)
      .map((t) => t.toolCallId),
  );
  for (const item of items) if (failing.has(item.id)) item.state = "failed";
  return items.length > 0 ? { source: "activity", items } : null;
}

export interface Walkthrough {
  turn: number;
  files: { path: string; change: string }[];
  tests: { runner: string; passed: number; failed: number; skipped: number }[];
  checks: { title: string; ok: boolean }[];
  approvalsAsked: number;
  problems: string[];
}

/** What the agent did in a turn: files changed, tests, browser checks, what it asked about and what still looks wrong. */
export function walkthrough(
  view: AgentViewModel | undefined,
  turn: number,
): Walkthrough | null {
  if (!view) return null;
  const files = new Map<string, string>();
  for (const diff of Object.values(view.diffs)) {
    if (diff.turn !== turn || diff.decision === "rejected") continue;
    for (const file of diff.files) files.set(file.path, file.change);
  }
  const tests = Object.values(view.tests)
    .filter((t) => t.turn === turn)
    .map(({ runner, passed, failed, skipped }) => ({
      runner,
      passed,
      failed,
      skipped,
    }));
  const checks = Object.values(view.tools)
    .filter((t) => t.turn === turn && t.tool === "run_session_browser_actions")
    .map((t) => ({
      title: t.summary || toolTitle(t),
      ok: t.status === "ok",
    }));
  const approvalsAsked = Object.values(view.approvals).filter(
    (a) => a.turn === turn,
  ).length;
  const problems: string[] = [];
  const last = tests.at(-1);
  if (last && last.failed > 0)
    problems.push(`The last test run still has ${last.failed} failing.`);
  const lastCheck = checks.at(-1);
  if (lastCheck && !lastCheck.ok)
    problems.push(`The last browser check did not pass: ${lastCheck.title}`);
  for (const error of view.errors)
    if (error.turn === turn) problems.push(error.message);
  const worked =
    files.size > 0 ||
    tests.length > 0 ||
    checks.length > 0 ||
    approvalsAsked > 0;
  if (!worked) return null;
  return {
    turn,
    files: [...files].map(([path, change]) => ({ path, change })),
    tests,
    checks,
    approvalsAsked,
    problems,
  };
}
