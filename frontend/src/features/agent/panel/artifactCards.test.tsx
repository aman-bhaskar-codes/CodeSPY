import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";
import { emptyView } from "../state/viewModel";
import {
  Filmstrip,
  TaskListCard,
  WalkthroughCard,
  walkthroughFor,
} from "./artifactCards";

afterEach(cleanup);

function withPlan() {
  const view = emptyView("s");
  view.turn = 1;
  view.plans.p = {
    id: "p",
    requiresApproval: false,
    turn: 1,
    steps: [
      { id: "1", title: "Read the code", status: "completed" },
      { id: "2", title: "Fix the bug", status: "in_progress" },
    ],
  };
  view.timeline.push({ kind: "plan", id: "p", seq: 1, turn: 1 });
  return view;
}

describe("the task list card", () => {
  it("renders nothing when there is nothing to show", () => {
    const { container } = render(<TaskListCard view={emptyView("s")} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("counts progress, says each state in words, and folds away", async () => {
    render(<TaskListCard view={withPlan()} />);
    expect(screen.getByText("1 of 2 done")).toBeInTheDocument();
    expect(screen.getByText("Read the code").closest("li")).toHaveTextContent(
      "(done)",
    );
    expect(screen.getByText("Fix the bug").closest("li")).toHaveTextContent(
      "(in progress)",
    );
    const head = screen.getByRole("button", { name: /Task list/ });
    await userEvent.setup().click(head);
    expect(head).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Fix the bug")).toBeNull();
  });
});

describe("the walkthrough card", () => {
  it("says plainly when nothing is left open", () => {
    render(
      <WalkthroughCard
        data={{
          turn: 1,
          files: [{ path: "a.py", change: "create" }],
          tests: [{ runner: "pytest", passed: 2, failed: 0, skipped: 0 }],
          checks: [],
          approvalsAsked: 1,
          problems: [],
        }}
      />,
    );
    expect(screen.getByText("a.py", { exact: false })).toBeInTheDocument();
    expect(screen.getByText("pytest: 2 passed, 0 failed")).toBeInTheDocument();
    expect(screen.getByText(/Nothing left open/)).toBeInTheDocument();
  });

  it("lists what is still open", () => {
    render(
      <WalkthroughCard
        data={{
          turn: 1,
          files: [],
          tests: [],
          checks: [{ title: "x", ok: false }],
          approvalsAsked: 0,
          problems: ["The last browser check did not pass: x"],
        }}
      />,
    );
    expect(screen.getByText("Still open")).toBeInTheDocument();
    expect(screen.getByText(/did not pass/)).toBeInTheDocument();
  });

  it("is held back while the agent is still working", () => {
    const view = emptyView("s");
    view.turn = 1;
    view.status = "running";
    view.approvals.a = {
      id: "a",
      kind: "tool_call",
      ref: "t",
      reason: "",
      ruleMatched: null,
      expiresAt: "",
      status: "approved",
      turn: 1,
    };
    expect(walkthroughFor(view)).toBeNull();
    view.status = "idle";
    expect(walkthroughFor(view)?.approvalsAsked).toBe(1);
  });
});

describe("the artifact cards for assistive technology", () => {
  it("have names and no structural violations", async () => {
    render(
      <>
        <TaskListCard view={withPlan()} />
        <WalkthroughCard
          data={{
            turn: 1,
            files: [{ path: "a.py", change: "create" }],
            tests: [{ runner: "pytest", passed: 1, failed: 1, skipped: 0 }],
            checks: [],
            approvalsAsked: 0,
            problems: ["The last test run still has 1 failing."],
          }}
        />
      </>,
    );
    const result = await axe.run(document.body, {
      rules: {
        "color-contrast": { enabled: false },
        region: { enabled: false },
      },
    });
    expect(result.violations.map((v) => v.id)).toEqual([]);
  });
});

describe("the filmstrip", () => {
  const jpeg = "/9j/4AAQ";
  const frames = [
    { index: 0, label: "1. Type into the Task textbox", jpeg_base64: jpeg },
    { index: 1, label: "2. Click the Add task button", jpeg_base64: jpeg },
  ];

  it("fetches nothing until asked, then lets you pick a step", async () => {
    const load = vi.fn().mockResolvedValue(frames);
    render(<Filmstrip count={2} load={load} />);
    expect(load).not.toHaveBeenCalled();
    const person = userEvent.setup();
    await person.click(
      screen.getByRole("button", { name: "Show 2 pictures of this check" }),
    );
    expect(
      await screen.findByRole("img", { name: frames[0]!.label }),
    ).toBeInTheDocument();
    await person.click(screen.getByRole("button", { name: frames[1]!.label }));
    expect(
      screen.getByRole("img", { name: frames[1]!.label }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: frames[1]!.label }),
    ).toHaveAttribute("aria-pressed", "true");
  });

  it("says so when the pictures cannot be had", async () => {
    render(<Filmstrip count={1} load={() => Promise.reject(new Error("x"))} />);
    await userEvent.setup().click(screen.getByRole("button"));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "could not be loaded",
    );
    expect(screen.getByRole("button")).toBeInTheDocument();
  });

  it("has no structural accessibility violations", async () => {
    const load = vi.fn().mockResolvedValue(frames);
    render(<Filmstrip count={2} load={load} />);
    await userEvent.setup().click(screen.getByRole("button"));
    await screen.findByRole("figure");
    const result = await axe.run(document.body, {
      rules: {
        "color-contrast": { enabled: false },
        region: { enabled: false },
      },
    });
    expect(result.violations.map((v) => v.id)).toEqual([]);
  });
});
