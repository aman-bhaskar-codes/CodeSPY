import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../../api/client";
import type { AgentCommands } from "../commands";
import { CodingScenario } from "../fake/codingScenario";
import { foldEvents } from "../state/reduceAgentEvent";
import type { AgentViewModel } from "../state/viewModel";
import { AgentLog } from "./AgentLog";
import { AgentPanel } from "./AgentPanel";
import { ErrorCard, errorKind } from "./cards";
import { DiffReview } from "./DiffReview";

afterEach(cleanup);

const ID = "10000000-0000-4000-8000-0000000000a2";

function commands(): AgentCommands {
  return {
    sendMessage: vi.fn().mockResolvedValue(undefined),
    loadFrames: vi.fn().mockResolvedValue([]),
    answerApproval: vi.fn().mockResolvedValue(undefined),
    decidePatch: vi.fn().mockResolvedValue(undefined),
    interrupt: vi.fn().mockResolvedValue(undefined),
    setMode: vi.fn().mockResolvedValue(undefined),
    setTakeOver: vi.fn().mockResolvedValue(undefined),
    restoreCheckpoint: vi.fn().mockResolvedValue(undefined),
    readFile: vi.fn().mockResolvedValue({
      path: "a.py",
      content: "x",
      sha256: "h",
      size: 1,
      revision: 0,
    }),
    writeFile: vi
      .fn()
      .mockResolvedValue({ path: "a.py", sha256: "h2", revision: 1 }),
  };
}

/** The scenario played up to a point the test chooses, as the view the panel would show. */
function at(
  step: "idle" | "patch" | "tests" | "failing" | "done",
): AgentViewModel {
  const s = new CodingScenario(ID);
  s.agent.run();
  const view = () => foldEvents(ID, s.agent.delivered);
  if (step === "idle") return view();
  s.sendMessage("fix the failing test", "k");
  s.agent.run();
  if (step === "patch") return view();
  s.decidePatch("patch1", { decision: "apply", hunks: ["h1", "h2"] });
  s.agent.run();
  if (step === "tests") return view();
  s.resolveApproval("a2", {
    decision: "approved",
    scope: "session_rule",
    rule: "run_tests *",
  });
  s.agent.run();
  if (step === "failing") return view();
  s.decidePatch("patch2", { decision: "apply" });
  s.agent.run();
  return view();
}

function mount(
  view: AgentViewModel | undefined,
  cmds = commands(),
  state: "live" | "reconnecting" = "live",
) {
  const onReview = vi.fn();
  render(
    <AgentPanel
      sessionId={ID}
      view={view}
      connection={{ state, lastSeq: view?.lastSeq ?? 0 }}
      commands={cmds}
      onReview={onReview}
    />,
  );
  return { cmds, onReview };
}

describe("the agent panel", () => {
  it("explains what the agent can do when the conversation is empty", () => {
    mount(at("idle"));
    expect(screen.getByText(/waits for your\s+approval/)).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Ready");
    expect(screen.getByLabelText("Message the agent")).toBeEnabled();
  });

  it("sends a message with Ctrl+Enter and clears the box when it was accepted", async () => {
    const user = userEvent.setup();
    const { cmds } = mount(at("idle"));
    const box = screen.getByLabelText("Message the agent");
    await user.type(box, "fix the failing test");
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(cmds.sendMessage).toHaveBeenCalledWith(ID, "fix the failing test");
    expect(box).toHaveValue("");
  });

  it("keeps the text and says so when sending fails", async () => {
    const user = userEvent.setup();
    const cmds = commands();
    vi.mocked(cmds.sendMessage).mockRejectedValue(
      new ApiError(409, "invalid_transition"),
    );
    mount(at("idle"), cmds);
    const box = screen.getByLabelText("Message the agent");
    await user.type(box, "again");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "no longer applies",
    );
    expect(box).toHaveValue("again");
  });

  it("labels the budget as an estimate", () => {
    mount(at("done"));
    expect(screen.getByText(/\(estimate\)/)).toBeInTheDocument();
  });

  it("shows the patch approval with a review button and no command buttons", async () => {
    const user = userEvent.setup();
    const { onReview, cmds } = mount(at("patch"));
    const approval = screen.getByRole("region", { name: "Approval needed" });
    expect(
      within(approval).getByText(/Review the changes to 2 files/),
    ).toBeInTheDocument();
    expect(
      within(approval).queryByRole("button", { name: "Allow once" }),
    ).toBeNull();
    await user.click(
      within(approval).getByRole("button", { name: "Review changes" }),
    );
    expect(onReview).toHaveBeenCalledWith("patch1");
    await user.click(
      within(approval).getByRole("button", { name: "Reject all" }),
    );
    expect(cmds.answerApproval).toHaveBeenCalledWith(ID, "a1", {
      decision: "rejected",
    });
    expect(screen.getByLabelText("Message the agent")).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Waiting for your approval",
    );
  });

  it("offers allow once, always allow with its rule, and deny for a command", async () => {
    const user = userEvent.setup();
    const { cmds } = mount(at("tests"));
    const approval = screen.getByRole("region", { name: "Approval needed" });
    expect(within(approval).getByText(/npm test/)).toBeInTheDocument();
    expect(
      within(approval).getAllByText(/run_tests \*/).length,
    ).toBeGreaterThan(0);
    await user.click(
      within(approval).getByRole("button", { name: "Always allow" }),
    );
    expect(cmds.answerApproval).toHaveBeenCalledWith(ID, "a2", {
      decision: "approved",
      scope: "session_rule",
      rule: "run_tests *",
    });
  });

  it("has no accessibility violations while an approval waits (structure and names; contrast is checked in the browser)", async () => {
    mount(at("tests"));
    const result = await axe.run(document.body, {
      rules: { "color-contrast": { enabled: false } },
    });
    expect(result.violations.map((v) => v.id)).toEqual([]);
  });

  it("shows tool output on request, test counts and the failing test", async () => {
    const user = userEvent.setup();
    mount(at("failing"));
    const tests = screen.getByRole("article", { name: "Test result" });
    expect(tests).toHaveTextContent("11 passed, 1 failed, 0 skipped");
    expect(within(tests).getByText("test_token_expiry")).toBeInTheDocument();
    const tool = screen.getByRole("article", { name: "Tool call: run_tests" });
    expect(within(tool).queryByText(/FAIL/)).toBeNull();
    await user.click(within(tool).getByRole("button", { name: "Show output" }));
    expect(
      within(tool).getByText(/FAIL test_token_expiry/),
    ).toBeInTheDocument();
    expect(
      within(tool).getByRole("button", { name: "Hide output" }),
    ).toHaveAttribute("aria-expanded", "true");
  });

  it("records what was decided on a patch and the evidence behind the answer", () => {
    mount(at("done"));
    expect(
      screen.getAllByRole("article", { name: "Proposed changes" })[0],
    ).toHaveTextContent("2 of 3 hunks applied");
    const evidence = screen.getByRole("list", {
      name: "Evidence for this answer",
    });
    expect(within(evidence).getAllByRole("listitem")).toHaveLength(2);
    expect(evidence).toHaveTextContent("All 12 tests pass after the change.");
    expect(screen.getByRole("status")).toHaveTextContent("Ready");
    expect(
      screen.getByRole("meter", { name: "Budget used" }),
    ).toBeInTheDocument();
  });

  it("stops the agent with Escape only while it is working", async () => {
    const user = userEvent.setup();
    const s = new CodingScenario(ID);
    s.agent.run();
    s.sendMessage("go", "k");
    s.agent.run(3);
    const running = foldEvents(ID, s.agent.delivered);
    expect(running.status).toBe("running");
    const { cmds } = mount(running);
    screen.getByRole("list", { name: "Agent timeline" }).focus();
    await user.keyboard("{Escape}");
    expect(cmds.interrupt).toHaveBeenCalledWith(ID);
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    cleanup();
    const { cmds: other } = mount(at("idle"));
    await user.click(screen.getByLabelText("Message the agent"));
    await user.keyboard("{Escape}");
    expect(other.interrupt).not.toHaveBeenCalled();
  });

  it("tells the person when the stream is reconnecting", () => {
    mount(at("patch"), commands(), "reconnecting");
    expect(
      screen.getByText(/Reconnecting… \(last event \d+\)/),
    ).toBeInTheDocument();
  });

  it("renders the assistant's markdown without letting markup through", () => {
    const view = at("patch");
    const id = Object.keys(view.messages).find(
      (k) => view.messages[k]!.role === "assistant",
    )!;
    view.messages[id] = {
      ...view.messages[id]!,
      text: '**bold** <img src=x onerror="window.pwned=1"> [x](javascript:alert(1))',
    };
    const { container } = render(
      <AgentPanel
        sessionId={ID}
        view={view}
        connection={{ state: "live", lastSeq: 1 }}
        commands={commands()}
        onReview={() => {}}
      />,
    );
    expect(screen.getAllByText("bold").length).toBeGreaterThan(0);
    expect(
      container.querySelector("img[onerror], a[href^='javascript']"),
    ).toBeNull();
  });
});

describe("the agent log", () => {
  it("shows what a command printed, as text, and is empty before any command ran", () => {
    render(<AgentLog view={at("patch")} />);
    expect(
      screen.getByText("The agent has not run any command yet."),
    ).toBeInTheDocument();
    cleanup();
    render(<AgentLog view={at("failing")} />);
    const log = screen.getByRole("list", { name: "Agent command output" });
    expect(within(log).getByText("npm test")).toBeInTheDocument();
    expect(
      within(log).getByText(/Tests: 1 failed, 11 passed/),
    ).toBeInTheDocument();
  });
});

describe("the diff review", () => {
  function review() {
    const diff = at("patch").diffs["patch1"]!;
    const onDecide = vi.fn().mockResolvedValue(undefined);
    const onClose = vi.fn();
    render(
      <DiffReview open diff={diff} onClose={onClose} onDecide={onDecide} />,
    );
    return { onDecide, onClose };
  }

  it("starts with every hunk accepted and applies exactly the ones left ticked", async () => {
    const user = userEvent.setup();
    const { onDecide, onClose } = review();
    expect(
      screen.getByRole("button", { name: "Apply 3 of 3 hunks" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: /tokens\.py/ }));
    await user.click(
      screen.getByRole("button", { name: "Apply 2 of 3 hunks" }),
    );
    expect(onDecide).toHaveBeenCalledWith({
      decision: "apply",
      hunks: ["h1", "h2"],
    });
    expect(onClose).toHaveBeenCalled();
  });

  it("sends no hunk list when all are applied, and rejects the whole patch on request", async () => {
    const user = userEvent.setup();
    const first = review();
    await user.click(
      screen.getByRole("button", { name: "Apply 3 of 3 hunks" }),
    );
    expect(first.onDecide).toHaveBeenCalledWith({
      decision: "apply",
      hunks: undefined,
    });
    cleanup();
    const second = review();
    await user.click(screen.getByRole("button", { name: "Reject all" }));
    expect(second.onDecide).toHaveBeenCalledWith({ decision: "reject" });
  });

  it("accepts with Enter, rejects with Delete, and shows the hunk in focus", async () => {
    const user = userEvent.setup();
    review();
    const boxes = screen.getAllByRole("checkbox");
    boxes[1]!.focus();
    await user.keyboard("{Delete}");
    expect(boxes[1]).not.toBeChecked();
    expect(
      screen.getByRole("button", { name: "Apply 2 of 3 hunks" }),
    ).toBeInTheDocument();
    await user.keyboard("{Enter}");
    expect(boxes[1]).toBeChecked();
    expect(
      screen.getByRole("region", { name: /Changes in backend\/app\/auth\.py/ }),
    ).toHaveTextContent("return age >= limit");
  });

  it("disables Apply when nothing is ticked and keeps the dialog open on failure", async () => {
    const user = userEvent.setup();
    const diff = at("patch").diffs["patch1"]!;
    const onDecide = vi.fn().mockRejectedValue(new ApiError(422, "invalid"));
    const onClose = vi.fn();
    render(
      <DiffReview open diff={diff} onClose={onClose} onDecide={onDecide} />,
    );
    await user.click(screen.getByRole("button", { name: "Reject all" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "did not accept",
    );
    expect(onClose).not.toHaveBeenCalled();
    for (const box of screen.getAllByRole("checkbox")) await user.click(box);
    expect(
      screen.getByRole("button", { name: "Apply 0 of 3 hunks" }),
    ).toBeDisabled();
  });
});

it("exposes a workflow catalogue with the keyboard and keeps focus on its control", async () => {
  const user = userEvent.setup();
  const view = at("idle");
  view.workflows[1] = {
    workflow: "reverse_engineer",
    mode: "act",
    skill: "trace-feature",
    tools: [{ id: "mcp_get_evidence", source: "codespy_mcp" }],
  };
  view.timeline.push({
    kind: "workflow",
    id: "1",
    seq: view.lastSeq + 1,
    turn: 1,
  });
  mount(view);
  const workflow = screen.getByRole("region", { name: "Workflow" });
  expect(workflow).toHaveTextContent("Reverse engineer");
  expect(workflow).toHaveTextContent("Skill · Trace a feature");
  const summary = within(workflow).getByText("Offered tools (1)");
  summary.focus();
  await user.keyboard("{Enter}");
  expect(summary).toHaveAttribute("aria-expanded", "true");
  expect(within(workflow).getByText("mcp_get_evidence")).toBeVisible();
  expect(within(workflow).getByText("CodeSPY MCP")).toBeVisible();
  expect(summary).toHaveFocus();
});

describe("the approvals queue and the file-level review", () => {
  it("lists what the agent waits for and keeps working with the cards", () => {
    mount(at("patch"));
    const queue = screen.getByRole("navigation", { name: "Waiting for you" });
    expect(queue).toHaveTextContent(/answer(s)? needed/);
    expect(within(queue).getAllByRole("link").length).toBeGreaterThan(0);
  });

  it("shows no queue when nothing waits", () => {
    mount(at("idle"));
    expect(
      screen.queryByRole("navigation", { name: "Waiting for you" }),
    ).not.toBeInTheDocument();
  });

  it("accepts or leaves out every hunk of one file at once", async () => {
    const user = userEvent.setup();
    const diff = at("patch").diffs["patch1"]!;
    const onDecide = vi.fn().mockResolvedValue(undefined);
    render(
      <DiffReview open diff={diff} onClose={vi.fn()} onDecide={onDecide} />,
    );
    const file = diff.files[0]!.path;
    await user.click(screen.getByRole("button", { name: `Leave out ${file}` }));
    const left = diff.files[0]!.hunks!.length;
    expect(
      screen.getByRole("button", {
        name: new RegExp(`^Apply ${3 - left} of 3`),
      }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: `Accept ${file}` }));
    expect(
      screen.getByRole("button", { name: "Apply 3 of 3 hunks" }),
    ).toBeInTheDocument();
  });
});

describe("error states", () => {
  const base = { seq: 1, scope: "turn", turn: 1, message: "m" } as const;

  it("tells quota, key, tool, unknown outcome and ceiling apart", () => {
    const title = (code: string, retryable = true) =>
      errorKind({ ...base, code, retryable }).title;
    expect(title("model_quota_exhausted", false)).toBe("Model quota used up");
    expect(title("model_authentication", false)).toBe("Model key refused");
    expect(title("model_timeout")).toBe("Model unavailable");
    expect(title("tool_unavailable")).toBe("Tool unavailable");
    expect(title("outcome_unknown")).toBe("Outcome unknown");
    expect(title("turn_step_ceiling", false)).toBe("Stopped before finishing");
    expect(title("zzz")).toBe("Something went wrong");
  });

  it("does not suggest waiting when the quota is spent", () => {
    render(
      <ErrorCard
        error={{
          ...base,
          code: "model_quota_exhausted",
          retryable: false,
          message: "Quota used.",
        }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Waiting will not help",
    );
  });
});
