import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { foldEvents } from "../state/reduceAgentEvent";
import type { MessageView } from "../state/viewModel";
import type { AgentCommands } from "../commands";
import { ApprovalCard, MessageItem } from "./cards";
import { vi } from "vitest";

afterEach(cleanup);

const view = foldEvents("10000000-0000-4000-8000-0000000000a2", []);

function user(text: string): MessageView {
  return { role: "user", text, claimIds: [], completed: true } as never;
}

describe("a long request", () => {
  it("shows its start with a control to read the rest", async () => {
    const text = "Build a tracker. " + "More detail. ".repeat(60) + "THE END";
    render(<MessageItem message={user(text)} view={view} />);
    const article = screen.getByRole("article", { name: "You said" });
    expect(article).not.toHaveTextContent("THE END");
    const more = screen.getByRole("button", { name: "Show more" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    await userEvent.setup().click(more);
    expect(article).toHaveTextContent("THE END");
    expect(screen.getByRole("button", { name: "Show less" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });

  it("is shown whole, with no control, when it is short", () => {
    render(<MessageItem message={user("Fix the test")} view={view} />);
    expect(screen.getByText("Fix the test")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("a plan waiting for approval", () => {
  function planView() {
    const v = foldEvents("10000000-0000-4000-8000-0000000000a2", []);
    v.plans.p1 = {
      id: "p1",
      requiresApproval: true,
      turn: 1,
      steps: [
        { id: "s1", title: "Read the code", status: "pending" },
        { id: "s2", title: "Fix the bug", status: "pending" },
      ],
    };
    return v;
  }
  const approval = {
    id: "appr-p1",
    kind: "plan" as const,
    ref: "p1",
    reason: "plan",
    ruleMatched: null,
    expiresAt: "2030-01-01T00:00:00Z",
    status: "pending" as const,
    turn: 1,
  };
  function mountPlan() {
    const commands = {
      answerApproval: vi.fn().mockResolvedValue(undefined),
      sendMessage: vi.fn().mockResolvedValue(undefined),
    } as unknown as AgentCommands;
    render(
      <ApprovalCard
        approval={approval}
        view={planView()}
        commands={commands}
        sessionId="s"
        onReview={() => {}}
      />,
    );
    return commands;
  }

  it("approves without sending any message", async () => {
    const commands = mountPlan();
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Approve plan" }));
    expect(commands.answerApproval).toHaveBeenCalledWith("s", "appr-p1", {
      decision: "approved",
    });
    expect(commands.sendMessage).not.toHaveBeenCalled();
  });

  it("sends the step comments back when the plan is rejected", async () => {
    const commands = mountPlan();
    const person = userEvent.setup();
    await person.type(
      screen.getByRole("textbox", { name: "Comment on step 2: Fix the bug" }),
      "Add a test first",
    );
    await person.click(
      screen.getByRole("button", { name: "Reject and send comments" }),
    );
    expect(commands.answerApproval).toHaveBeenCalledWith("s", "appr-p1", {
      decision: "rejected",
    });
    expect(commands.sendMessage).toHaveBeenCalledWith(
      "s",
      "Please revise the plan:\nStep 2 (Fix the bug): Add a test first",
    );
  });

  it("rejects plainly when no step has a comment", async () => {
    const commands = mountPlan();
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Reject plan" }));
    expect(commands.sendMessage).not.toHaveBeenCalled();
  });
});
