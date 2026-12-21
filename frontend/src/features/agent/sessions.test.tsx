import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import * as commandsModule from "./commands";
import type { AgentCommands } from "./commands";
import type { AgentEvent } from "./protocol";
import { AgentPanel } from "./panel/AgentPanel";
import { AgentStartSlot } from "./slots";
import { foldEvents } from "./state/reduceAgentEvent";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.history.replaceState(null, "", "/");
});

const ID = "10000000-0000-4000-8000-0000000000b1";
let seq = 0;
function ev(
  type: string,
  payload: Record<string, unknown>,
  turn = 1,
): AgentEvent {
  seq += 1;
  return {
    v: 1,
    session_id: ID,
    seq,
    type,
    ts: "2026-11-25T10:00:00.000Z",
    turn,
    payload,
  } as AgentEvent;
}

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

function session(mode: "plan" | "act", ...more: AgentEvent[]) {
  const events = [
    ev("session.created", {
      mode,
      base_snapshot_id: "s",
      model_profile: "agent",
      limits: { max_steps: 1, max_tool_calls: 1, cost_micros_limit: 1 },
    }),
    ev("session.status", { status: "idle" }),
    ...more,
  ];
  // Events are numbered in the order the session holds them, however they were built.
  return foldEvents(
    ID,
    events.map((event, i) => ({ ...event, seq: i + 1 }) as AgentEvent),
  );
}

function mount(
  view: ReturnType<typeof session>,
  cmds = commands(),
  onBack?: () => void,
) {
  render(
    <AgentPanel
      sessionId={ID}
      view={view}
      connection={{ state: "live", lastSeq: view.lastSeq }}
      commands={cmds}
      onReview={() => {}}
      onBack={onBack}
    />,
  );
  return cmds;
}

const checkpointed = (status = "idle") =>
  session(
    "act",
    ev("message.user", { message_id: "u1", text: "go" }),
    ev("session.status", { status: "running" }),
    ev("workspace.revision", {
      revision: 1,
      author: "agent",
      changed_paths: ["a.py"],
      checkpoint_id: "cp1",
    }),
    ev("checkpoint.created", {
      checkpoint_id: "cp1",
      label: "After applying 2 hunks",
      revision: 1,
      turn: 1,
    }),
    ev("workspace.revision", {
      revision: 2,
      author: "agent",
      changed_paths: ["a.py", "b.py"],
      checkpoint_id: "cp2",
    }),
    ev("workspace.revision", {
      revision: 3,
      author: "user",
      changed_paths: ["c.py"],
    }),
    ev("session.status", { status }),
  );

describe("the mode switch", () => {
  it("shows the mode and switches it between turns", async () => {
    const user = userEvent.setup();
    const cmds = mount(session("act"));
    const group = screen.getByRole("group", { name: "Mode" });
    expect(within(group).getByRole("button", { name: "Act" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await user.click(within(group).getByRole("button", { name: "Plan" }));
    expect(cmds.setMode).toHaveBeenCalledWith(ID, "plan");
  });

  it("is closed while the agent works, and says why", () => {
    mount(session("act", ev("session.status", { status: "running" })));
    const other = within(screen.getByRole("group", { name: "Mode" })).getByRole(
      "button",
      { name: "Plan" },
    );
    expect(other).toBeDisabled();
    expect(other).toHaveAttribute(
      "title",
      expect.stringContaining("between turns"),
    );
  });

  it("reports a refused switch", async () => {
    const user = userEvent.setup();
    const cmds = commands();
    vi.mocked(cmds.setMode).mockRejectedValue(
      new ApiError(409, "invalid_transition"),
    );
    mount(session("act"), cmds);
    await user.click(screen.getByRole("button", { name: "Plan" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("moved on");
  });

  it("offers a way back to the sessions list when there is one", async () => {
    const user = userEvent.setup();
    const back = vi.fn();
    mount(session("act"), commands(), back);
    await user.click(screen.getByRole("button", { name: "Back to sessions" }));
    expect(back).toHaveBeenCalled();
  });
});

describe("plan mode", () => {
  const patch = [
    ev("tool.call.proposed", {
      tool_call_id: "t1",
      tool: "apply_patch",
      class: "edit",
      args_preview: "a.py",
    }),
    ev("diff.proposed", {
      patch_id: "t1",
      base_revision: 0,
      files: [
        {
          path: "a.py",
          change: "modify",
          hunks: [
            {
              hunk_id: "h1",
              old_start: 1,
              old_lines: 1,
              new_start: 1,
              new_lines: 1,
              preview: "-a\n+b",
            },
          ],
        },
      ],
    }),
    ev("approval.requested", {
      approval_id: "ap1",
      subject: { kind: "patch", ref: "t1" },
      expires_at: "2026-11-25T10:30:00.000Z",
    }),
    ev("session.status", { status: "waiting_approval" }),
  ];

  it("never offers to review or apply an edit", () => {
    mount(session("plan", ...patch));
    expect(screen.queryByRole("button", { name: "Review changes" })).toBeNull();
    // A tool row named apply_patch is a disclosure (aria-expanded), not an action.
    expect(
      screen
        .queryAllByRole("button", { name: /apply/i })
        .filter((button) => !button.hasAttribute("aria-expanded")),
    ).toEqual([]);
    expect(
      screen.getByText("Edits are not allowed in plan mode."),
    ).toBeInTheDocument();
  });

  it("says in the message box that nothing will be changed", () => {
    mount(session("plan"));
    expect(
      screen.getByText(/Plan mode: the agent reads and plans/),
    ).toBeInTheDocument();
  });

  it("offers the review in act mode, for contrast", () => {
    mount(session("act", ...patch));
    expect(
      screen.getAllByRole("button", { name: "Review changes" }).length,
    ).toBeGreaterThan(0);
  });

  it("asks to approve a plan and sends the answer", async () => {
    const user = userEvent.setup();
    const plan = [
      ev("plan.proposed", {
        plan_id: "p1",
        requires_approval: true,
        steps: [
          { id: "s1", title: "Read the code", status: "pending" },
          { id: "s2", title: "Write the fix", status: "pending" },
        ],
      }),
      ev("approval.requested", {
        approval_id: "ap2",
        subject: { kind: "plan", ref: "p1" },
        expires_at: "2026-11-25T10:30:00.000Z",
      }),
      ev("session.status", { status: "waiting_approval" }),
    ];
    const cmds = mount(session("plan", ...plan));
    expect(screen.getByRole("article", { name: "Plan" })).toHaveTextContent(
      "Write the fix",
    );
    await user.click(screen.getByRole("button", { name: "Approve plan" }));
    expect(cmds.answerApproval).toHaveBeenCalledWith(ID, "ap2", {
      decision: "approved",
    });
    cleanup();
    const other = mount(session("plan", ...plan));
    await user.click(screen.getByRole("button", { name: "Reject plan" }));
    expect(other.answerApproval).toHaveBeenCalledWith(ID, "ap2", {
      decision: "rejected",
    });
  });
});

describe("checkpoints", () => {
  it("compares a checkpoint with now by the files changed after it", async () => {
    const user = userEvent.setup();
    mount(checkpointed());
    const card = screen.getByRole("article", {
      name: /Checkpoint: After applying 2 hunks/,
    });
    await user.click(within(card).getByRole("button", { name: "Compare" }));
    const dialog = await screen.findByRole("dialog", {
      name: "Changes since this checkpoint",
    });
    const files = within(dialog).getByRole("list", {
      name: "Files changed since the checkpoint",
    });
    expect(
      within(files)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual(["a.py", "b.py", "c.py"]); // revisions 2 and 3, after the checkpoint at revision 1
  });

  it("lists nothing when nothing changed since", async () => {
    const user = userEvent.setup();
    const view = session(
      "act",
      ev("workspace.revision", {
        revision: 1,
        author: "agent",
        changed_paths: ["a.py"],
      }),
      ev("checkpoint.created", {
        checkpoint_id: "cp1",
        label: "",
        revision: 1,
        turn: 1,
      }),
    );
    mount(view);
    await user.click(screen.getByRole("button", { name: "Compare" }));
    expect(
      await screen.findByText("No files have changed since this checkpoint."),
    ).toBeInTheDocument();
  });

  it.each([
    ["files", "Files", "Restore files"],
    ["conversation", "Conversation", "Restore conversation"],
    ["both", "Both", "Restore files and conversation"],
  ])("restores %s after confirmation", async (scope, label, button) => {
    const user = userEvent.setup();
    const cmds = mount(checkpointed());
    await user.click(screen.getByRole("button", { name: "Restore…" }));
    const dialog = await screen.findByRole("dialog", {
      name: "Restore this checkpoint",
    });
    expect(
      within(dialog).getByRole("radio", { name: new RegExp(`^${label}`) }),
    ).toBeInTheDocument();
    await user.click(
      within(dialog).getByRole("radio", { name: new RegExp(`^${label}`) }),
    );
    await user.click(within(dialog).getByRole("button", { name: button }));
    expect(cmds.restoreCheckpoint).toHaveBeenCalledWith(ID, "cp1", scope);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("starts on files, never restores without the button, and can be cancelled", async () => {
    const user = userEvent.setup();
    const cmds = mount(checkpointed());
    await user.click(screen.getByRole("button", { name: "Restore…" }));
    const dialog = await screen.findByRole("dialog", {
      name: "Restore this checkpoint",
    });
    expect(within(dialog).getByRole("radio", { name: /^Files/ })).toBeChecked();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(cmds.restoreCheckpoint).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("cannot restore while the agent works", () => {
    mount(checkpointed("running"));
    const button = screen.getByRole("button", { name: "Restore…" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute(
      "title",
      expect.stringContaining("Stop the agent"),
    );
  });

  it("keeps the dialog open and says why when the restore is refused", async () => {
    const user = userEvent.setup();
    const cmds = commands();
    vi.mocked(cmds.restoreCheckpoint).mockRejectedValue(
      new ApiError(404, "checkpoint_not_found"),
    );
    mount(checkpointed(), cmds);
    await user.click(screen.getByRole("button", { name: "Restore…" }));
    const dialog = await screen.findByRole("dialog", {
      name: "Restore this checkpoint",
    });
    await user.click(
      within(dialog).getByRole("button", { name: "Restore files" }),
    );
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "no longer exists",
    );
  });

  it("shows what was restored", () => {
    const view = session(
      "act",
      ev("workspace.revision", {
        revision: 1,
        author: "agent",
        changed_paths: ["a.py"],
      }),
      ev("checkpoint.created", {
        checkpoint_id: "cp1",
        label: "x",
        revision: 1,
        turn: 1,
      }),
      ev("checkpoint.restored", { checkpoint_id: "cp1", restore: "both" }),
    );
    mount(view);
    expect(screen.getByText("restored: both")).toBeInTheDocument();
  });
});

describe("the sessions list and the model choice", () => {
  const props = { csrf: "tok", repositoryId: "r1", snapshotId: "s1" };

  it("lists earlier sessions and opens one", async () => {
    const user = userEvent.setup();
    vi.spyOn(commandsModule, "listAgentSessions").mockResolvedValue([
      {
        id: "10000000-0000-4000-8000-0000000000e1",
        status: "waiting_approval",
        mode: "act",
        title: "Fix the flaky test",
        updated_at: "t",
        cost_micros_settled: 0,
      },
      {
        id: "10000000-0000-4000-8000-0000000000e2",
        status: "idle",
        mode: "plan",
        title: "Explain auth",
        updated_at: "t",
        cost_micros_settled: 0,
      },
    ]);
    render(<AgentStartSlot {...props} />);
    const list = await screen.findByRole("list", { name: "Sessions" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    expect(list).toHaveTextContent("waiting approval");
    await user.click(
      within(list).getByRole("button", { name: "Open Explain auth" }),
    );
    expect(new URL(window.location.href).searchParams.get("agent")).toBe(
      "10000000-0000-4000-8000-0000000000e2",
    );
  });

  it("shows no list when the server has none, or cannot give one", async () => {
    vi.spyOn(commandsModule, "listAgentSessions").mockRejectedValue(
      new ApiError(404, "x"),
    );
    render(<AgentStartSlot {...props} />);
    expect(
      await screen.findByRole("button", { name: "Start agent session" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Sessions" })).toBeNull();
  });

  it("starts the session with the chosen model and mode", async () => {
    const user = userEvent.setup();
    vi.spyOn(commandsModule, "listAgentSessions").mockResolvedValue([]);
    const start = vi
      .spyOn(commandsModule, "startAgentSession")
      .mockResolvedValue({ id: "10000000-0000-4000-8000-0000000000e3" });
    render(<AgentStartSlot {...props} />);
    await user.selectOptions(screen.getByLabelText("Model"), "deep");
    await user.selectOptions(screen.getByLabelText("Mode"), "plan");
    await user.click(
      screen.getByRole("button", { name: "Start agent session" }),
    );
    await waitFor(() =>
      expect(start).toHaveBeenCalledWith(
        "tok",
        "r1",
        "s1",
        "plan",
        undefined,
        "deep",
      ),
    );
  });
});
