import { describe, expect, it, vi, type Mock } from "vitest";
import type { AgentEvent } from "../../features/agent/protocol";
import {
  createWorkbenchBridge,
  parseWorkbenchAction,
  safePath,
  type WorkbenchHandlers,
} from "./workbenchBridge";

function proposed(
  id: string,
  args: unknown,
  tool = "workbench_action",
): AgentEvent {
  return {
    v: 1,
    seq: 1,
    turn: 1,
    session_id: "s",
    ts: "2026-12-21T00:00:00Z",
    type: "tool.call.proposed",
    payload: {
      tool_call_id: id,
      tool,
      class: "read",
      args_preview: JSON.stringify(args),
    },
  } as AgentEvent;
}

type Mocked = { [K in keyof WorkbenchHandlers]: Mock };

function handlers(): Mocked {
  return {
    openFile: vi.fn(),
    revealRange: vi.fn(),
    showDiff: vi.fn(),
    showTerminal: vi.fn(),
    showPreview: vi.fn(),
    showProblems: vi.fn(),
  };
}

describe("safePath", () => {
  it.each(["a.py", "src/app/main.py"])("accepts %s", (p) =>
    expect(safePath(p)).toBe(p),
  );
  it.each([
    "",
    "/etc/passwd",
    "../x",
    "a/../b",
    "a//b",
    "./a",
    "C:\\x",
    "file:///x",
    "a\\b",
    "a\0b",
  ])("refuses %j", (p) => expect(safePath(p)).toBeNull());
  it("refuses non-strings and very long paths", () => {
    expect(safePath(5)).toBeNull();
    expect(safePath("a".repeat(513))).toBeNull();
  });
});

describe("parseWorkbenchAction", () => {
  it("reads each action", () => {
    expect(
      parseWorkbenchAction('{"action":"open_file","path":"a.py"}'),
    ).toEqual({
      action: "open_file",
      path: "a.py",
    });
    expect(
      parseWorkbenchAction(
        '{"action":"reveal_range","path":"a.py","start_line":3}',
      ),
    ).toEqual({
      action: "reveal_range",
      path: "a.py",
      startLine: 3,
      endLine: 3,
    });
    expect(
      parseWorkbenchAction('{"action":"show_preview","port":5173}'),
    ).toEqual({
      action: "show_preview",
      port: 5173,
    });
    expect(parseWorkbenchAction('{"action":"show_terminal"}')).toEqual({
      action: "show_terminal",
    });
  });
  it.each([
    undefined,
    "not json",
    "[]",
    '{"action":"delete_all"}',
    '{"action":"open_file","path":"../x"}',
    '{"action":"reveal_range","path":"a","start_line":5,"end_line":2}',
    '{"action":"show_preview","port":80}',
  ])("returns null for %s", (text) =>
    expect(parseWorkbenchAction(text)).toBeNull(),
  );
});

describe("the bridge", () => {
  it("does nothing while Agent drives is off, and never replays those calls later", async () => {
    const h = handlers();
    let on = false;
    const bridge = createWorkbenchBridge({ enabled: () => on, handlers: h });
    expect(
      await bridge.handle(
        proposed("c1", { action: "open_file", path: "a.py" }),
      ),
    ).toBe(false);
    on = true;
    expect(
      await bridge.handle(
        proposed("c1", { action: "open_file", path: "a.py" }),
      ),
    ).toBe(false);
    expect(h.openFile).not.toHaveBeenCalled();
    expect(
      await bridge.handle(
        proposed("c2", { action: "open_file", path: "b.py" }),
      ),
    ).toBe(true);
    expect(h.openFile).toHaveBeenCalledWith("b.py");
  });

  it("ignores other tools and other events, and handles a call once", async () => {
    const h = handlers();
    const bridge = createWorkbenchBridge({ enabled: () => true, handlers: h });
    expect(
      await bridge.handle(
        proposed("c1", { action: "open_file", path: "a" }, "read_file"),
      ),
    ).toBe(false);
    const other = {
      ...proposed("c2", {}),
      type: "tool.call.started",
    } as AgentEvent;
    expect(await bridge.handle(other)).toBe(false);
    const first = proposed("c3", { action: "show_diff", path: "a.py" });
    expect(await bridge.handle(first)).toBe(true);
    expect(await bridge.handle(first)).toBe(false);
    expect(h.showDiff).toHaveBeenCalledTimes(1);
  });

  it("limits how often the screen can move", async () => {
    const h = handlers();
    let t = 0;
    const bridge = createWorkbenchBridge({
      enabled: () => true,
      handlers: h,
      maxPerWindow: 2,
      windowMs: 1000,
      now: () => t,
    });
    const results = [];
    for (const id of ["a", "b", "c"])
      results.push(
        await bridge.handle(proposed(id, { action: "show_problems" })),
      );
    expect(results).toEqual([true, true, false]);
    t = 2000;
    expect(
      await bridge.handle(proposed("d", { action: "show_problems" })),
    ).toBe(true);
  });

  it("waits while the person is typing, then follows again", async () => {
    const h = handlers();
    let t = 1000;
    const bridge = createWorkbenchBridge({
      enabled: () => true,
      handlers: h,
      now: () => t,
    });
    bridge.userActive();
    t = 2500; // 1.5 s after the last keystroke
    expect(
      await bridge.handle(proposed("a", { action: "show_problems" })),
    ).toBe(false);
    expect(h.showProblems).not.toHaveBeenCalled();
    t = 4500; // more than 3 s after
    expect(
      await bridge.handle(proposed("b", { action: "show_problems" })),
    ).toBe(true);
    expect(h.showProblems).toHaveBeenCalledTimes(1);
  });

  it("reports a failing handler without throwing", async () => {
    const h = handlers();
    h.showTerminal.mockRejectedValue(new Error("no terminal"));
    const onError = vi.fn();
    const bridge = createWorkbenchBridge({
      enabled: () => true,
      handlers: h,
      onError,
    });
    expect(
      await bridge.handle(proposed("c1", { action: "show_terminal" })),
    ).toBe(false);
    expect(onError).toHaveBeenCalledTimes(1);
  });
});
