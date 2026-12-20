import { describe, expect, it } from "vitest";
import { taskList, toolTitle, walkthrough } from "./artifacts";
import {
  emptyView,
  type AgentViewModel,
  type ToolView,
} from "../state/viewModel";

function tool(
  partial: Partial<ToolView> & Pick<ToolView, "id" | "tool">,
): ToolView {
  return {
    toolClass: "read",
    argsPreview: "",
    status: "ok",
    summary: "",
    stdout: "",
    stderr: "",
    truncated: false,
    redactions: 0,
    frameCount: 0,
    bytes: 0,
    evidence: [],
    turn: 1,
    ...partial,
  };
}

function viewWith(tools: ToolView[], extra: Partial<AgentViewModel> = {}) {
  const view = emptyView("s");
  view.turn = 1;
  for (const [index, t] of tools.entries()) {
    view.tools[t.id] = t;
    view.timeline.push({
      kind: "tool",
      id: t.id,
      seq: index + 1,
      turn: t.turn,
    });
  }
  return Object.assign(view, extra);
}

describe("the task list", () => {
  it("is nothing before the agent has done anything", () => {
    expect(taskList(emptyView("s"))).toBeNull();
    expect(taskList(undefined)).toBeNull();
  });

  it("follows the agent's plan when it wrote one", () => {
    const view = viewWith([]);
    view.plans.p = {
      id: "p",
      requiresApproval: true,
      turn: 1,
      steps: [
        { id: "1", title: "Read the code", status: "completed" },
        { id: "2", title: "Fix the bug", status: "in_progress" },
        { id: "3", title: "Add a test" },
        { id: "4", title: "Polish", status: "skipped" },
      ],
    };
    view.timeline.push({ kind: "plan", id: "p", seq: 9, turn: 1 });
    expect(taskList(view)).toEqual({
      source: "plan",
      items: [
        { id: "1", title: "Read the code", state: "done" },
        { id: "2", title: "Fix the bug", state: "doing" },
        { id: "3", title: "Add a test", state: "todo" },
        { id: "4", title: "Polish", state: "skipped" },
      ],
    });
  });

  it("otherwise lists what the agent did this turn, with a failing test marked", () => {
    const view = viewWith([
      tool({
        id: "a",
        tool: "create_file",
        summary: "1 file (server.py): +51 -0",
      }),
      tool({
        id: "b",
        tool: "run_tests",
        toolClass: "exec",
        status: "running",
      }),
      tool({ id: "c", tool: "load_skill" }),
      tool({ id: "d", tool: "read_file", turn: 0 }),
    ]);
    view.tests.t = {
      toolCallId: "a",
      runner: "pytest",
      passed: 0,
      failed: 1,
      skipped: 0,
      failures: [],
      turn: 1,
    };
    const list = taskList(view)!;
    expect(list.source).toBe("activity");
    expect(list.items).toEqual([
      { id: "a", title: "Create server.py", state: "failed" },
      { id: "b", title: "Run the tests", state: "doing" },
    ]);
  });

  it("names tools in words and falls back to the tool's own name", () => {
    expect(toolTitle(tool({ id: "x", tool: "git_diff" }))).toBe(
      "Look at the changes",
    );
    expect(toolTitle(tool({ id: "x", tool: "odd_new_tool" }))).toBe(
      "odd new tool",
    );
  });
});

describe("the walkthrough", () => {
  it("is nothing for a turn that only talked", () => {
    expect(
      walkthrough(viewWith([tool({ id: "r", tool: "read_file" })]), 1),
    ).toBeNull();
  });

  it("gathers files, tests, browser checks and what still looks wrong", () => {
    const view = viewWith([
      tool({
        id: "b",
        tool: "run_session_browser_actions",
        status: "invalid",
        summary: "Browser check failed at step 3",
      }),
    ]);
    view.diffs.d = {
      patchId: "d",
      baseRevision: 1,
      hunksApplied: [],
      decision: "applied",
      turn: 1,
      files: [{ path: "public/index.html", change: "modify" }],
    };
    view.diffs.r = {
      patchId: "r",
      baseRevision: 1,
      hunksApplied: [],
      decision: "rejected",
      turn: 1,
      files: [{ path: "nope.py", change: "create" }],
    };
    view.tests.t = {
      toolCallId: "t",
      runner: "pytest",
      passed: 3,
      failed: 1,
      skipped: 0,
      failures: [],
      turn: 1,
    };
    const w = walkthrough(view, 1)!;
    expect(w.files).toEqual([{ path: "public/index.html", change: "modify" }]);
    expect(w.tests).toEqual([
      { runner: "pytest", passed: 3, failed: 1, skipped: 0 },
    ]);
    expect(w.checks).toEqual([
      { title: "Browser check failed at step 3", ok: false },
    ]);
    expect(w.problems).toEqual([
      "The last test run still has 1 failing.",
      "The last browser check did not pass: Browser check failed at step 3",
    ]);
  });
});
