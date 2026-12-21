import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SessionManager } from "./SessionManager";
import { toRows } from "./sessionRows";

afterEach(cleanup);

const now = Date.parse("2026-11-30T12:00:00Z");
const base = {
  mode: "act" as const,
  title: "",
  updated_at: "2026-11-30T11:00:00Z",
  cost_micros_settled: 0,
  repository_id: "r1",
  snapshot_id: "n1",
};

function rows() {
  return toRows(
    [
      {
        ...base,
        id: "11111111-aaaa",
        title: "Fix tokens",
        status: "waiting_approval",
        waiting: {
          approval_id: "appr-1",
          kind: "tool_call" as const,
          title: "Allow read_file",
          detail: "src/app.py",
          risk: "low" as const,
        },
      },
      {
        ...base,
        id: "22222222-bbbb",
        title: "Build tracker",
        status: "waiting_approval",
        waiting: {
          approval_id: "appr-2",
          kind: "patch" as const,
          title: "Review file changes",
          detail: "",
          risk: null,
        },
      },
      {
        ...base,
        id: "33333333-cccc",
        title: "Old work",
        status: "completed",
        last_message: "All done.",
      },
    ],
    now,
  );
}

function mount(overrides = {}) {
  const props = {
    rows: rows(),
    current: null,
    onOpen: vi.fn(),
    onAnswer: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
  render(<SessionManager {...props} />);
  return props;
}

describe("the session manager", () => {
  it("counts what needs the person and groups the rest", () => {
    mount();
    expect(screen.getByRole("status")).toHaveTextContent(
      "2 sessions need you.",
    );
    expect(
      screen.getByRole("region", { name: "needs you" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: "finished" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "running" })).toBeNull();
    expect(screen.getByText("All done.")).toBeInTheDocument();
  });

  it("answers a low-risk request in place, once", async () => {
    const props = mount();
    const box = screen.getByRole("group", {
      name: /Allow read_file in Fix tokens/,
    });
    await userEvent
      .setup()
      .click(within(box).getByRole("button", { name: "Allow once" }));
    expect(props.onAnswer).toHaveBeenCalledWith(props.rows[0], "approved");
  });

  it("can deny in place", async () => {
    const props = mount();
    const box = screen.getByRole("group", { name: /Allow read_file/ });
    await userEvent
      .setup()
      .click(within(box).getByRole("button", { name: "Deny" }));
    expect(props.onAnswer).toHaveBeenCalledWith(props.rows[0], "rejected");
  });

  it("sends anything but a low-risk tool call to be opened and read", async () => {
    const props = mount();
    const box = screen.getByRole("group", {
      name: /Review file changes in Build tracker/,
    });
    expect(
      within(box).queryByRole("button", { name: "Allow once" }),
    ).toBeNull();
    await userEvent
      .setup()
      .click(within(box).getByRole("button", { name: "Open to review" }));
    expect(props.onOpen).toHaveBeenCalledWith(props.rows[1]);
  });

  it("says when an answer could not be sent", async () => {
    mount({ onAnswer: vi.fn().mockRejectedValue(new Error("x")) });
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Allow once" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "could not be sent",
    );
  });

  it("offers a new session only where one can be started", async () => {
    mount();
    expect(screen.queryByRole("button", { name: "New session" })).toBeNull();
    cleanup();
    const onNew = vi.fn();
    mount({ onNew });
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "New session" }));
    expect(onNew).toHaveBeenCalled();
  });

  it("says nothing needs you when that is so", () => {
    mount({ rows: [] });
    expect(screen.getByRole("status")).toHaveTextContent("Nothing needs you.");
  });

  it("has no structural accessibility violations", async () => {
    mount({ onNew: () => {} });
    const result = await axe.run(document.body, {
      rules: {
        "color-contrast": { enabled: false },
        region: { enabled: false },
      },
    });
    expect(result.violations.map((v) => v.id)).toEqual([]);
  });
});
