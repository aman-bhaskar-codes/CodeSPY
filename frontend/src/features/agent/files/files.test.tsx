import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../../api/client";
import type { AgentCommands, WorkspaceFile } from "../commands";
import type { AgentEvent } from "../protocol";
import { foldEvents } from "../state/reduceAgentEvent";
import type { AgentViewModel } from "../state/viewModel";
import { WorkspaceFilesDialog } from "./WorkspaceFilesDialog";

afterEach(cleanup);

const ID = "10000000-0000-4000-8000-0000000000f1";
const PATH = "backend/app/auth.py";

function file(content: string, sha: string, revision = 0): WorkspaceFile {
  return { path: PATH, content, sha256: sha, size: content.length, revision };
}

function view(
  status = "idle",
  revisions: {
    revision: number;
    author: "agent" | "user";
    paths: string[];
  }[] = [],
): AgentViewModel {
  const events: AgentEvent[] = [
    {
      v: 1,
      session_id: ID,
      seq: 1,
      type: "session.created",
      ts: "t",
      turn: 0,
      payload: {
        mode: "act",
        base_snapshot_id: "s",
        model_profile: "agent",
        limits: { max_steps: 1, max_tool_calls: 1, cost_micros_limit: 1 },
      },
    },
    {
      v: 1,
      session_id: ID,
      seq: 2,
      type: "session.status",
      ts: "t",
      turn: 0,
      payload: { status },
    },
    ...revisions.map(
      (r, i) =>
        ({
          v: 1,
          session_id: ID,
          seq: 3 + i,
          type: "workspace.revision",
          ts: "t",
          turn: 1,
          payload: {
            revision: r.revision,
            author: r.author,
            changed_paths: r.paths,
          },
        }) as AgentEvent,
    ),
  ];
  return foldEvents(ID, events);
}

function commands(overrides: Partial<AgentCommands> = {}): AgentCommands {
  return {
    sendMessage: vi.fn().mockResolvedValue(undefined),
    loadFrames: vi.fn().mockResolvedValue([]),
    answerApproval: vi.fn().mockResolvedValue(undefined),
    decidePatch: vi.fn().mockResolvedValue(undefined),
    interrupt: vi.fn().mockResolvedValue(undefined),
    setMode: vi.fn().mockResolvedValue(undefined),
    setTakeOver: vi.fn().mockResolvedValue(undefined),
    restoreCheckpoint: vi.fn().mockResolvedValue(undefined),
    readFile: vi.fn().mockResolvedValue(file("if now > exp:\n", "h0")),
    writeFile: vi
      .fn()
      .mockResolvedValue({ path: PATH, sha256: "h1", revision: 1 }),
    ...overrides,
  };
}

/** The dialog with a view the test can replace, as the live session does. */
function Harness({
  cmds,
  initial,
  expose,
}: {
  cmds: AgentCommands;
  initial: AgentViewModel;
  expose: (set: (v: AgentViewModel) => void) => void;
}) {
  const [current, setCurrent] = useState(initial);
  expose(setCurrent);
  return (
    <WorkspaceFilesDialog
      open
      onClose={() => {}}
      sessionId={ID}
      view={current}
      commands={cmds}
    />
  );
}

function mount(cmds: AgentCommands, initial = view()) {
  let set: (v: AgentViewModel) => void = () => {};
  render(<Harness cmds={cmds} initial={initial} expose={(s) => (set = s)} />);
  return { replace: (v: AgentViewModel) => act(() => set(v)) };
}

async function openFile(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText(/Open a file by path/), PATH);
  await user.click(screen.getByRole("button", { name: "Open" }));
  return screen.findByRole("textbox", { name: `Editing ${PATH}` });
}

describe("the files dialog", () => {
  it("lists the files the session changed, newest first, and opens one", async () => {
    const user = userEvent.setup();
    const cmds = commands();
    mount(
      cmds,
      view("idle", [
        { revision: 1, author: "agent", paths: ["a.py", "b.py"] },
        { revision: 2, author: "agent", paths: ["b.py", "c.py"] },
      ]),
    );
    const list = screen.getByRole("list", {
      name: "Files changed in this session",
    });
    expect(
      within(list)
        .getAllByRole("listitem")
        .map((li) => li.querySelector("code")?.textContent),
    ).toEqual(["b.py", "c.py", "a.py"]);
    await user.click(within(list).getByRole("button", { name: "Edit c.py" }));
    expect(cmds.readFile).toHaveBeenCalledWith(ID, "c.py");
  });

  it("says when nothing has changed and opens any file by path", async () => {
    const user = userEvent.setup();
    const cmds = commands();
    mount(cmds);
    expect(
      screen.getByText("No files have been changed yet."),
    ).toBeInTheDocument();
    const editor = await openFile(user);
    expect(editor).toHaveValue("if now > exp:\n");
    expect(cmds.readFile).toHaveBeenCalledWith(ID, PATH);
  });

  it("explains why a file cannot be opened", async () => {
    const user = userEvent.setup();
    const cmds = commands({
      readFile: vi.fn().mockRejectedValue(new ApiError(403, "sensitive_path")),
    });
    mount(cmds);
    await user.type(screen.getByLabelText(/Open a file by path/), ".env");
    await user.click(screen.getByRole("button", { name: "Open" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Credential files are not opened or changed here.",
    );
  });
});

describe("editing and saving", () => {
  it("saves with the hash the edit started from and reports the revision", async () => {
    const user = userEvent.setup();
    const cmds = commands();
    mount(cmds);
    const editor = await openFile(user);
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.clear(editor);
    await user.type(editor, "if now >= exp:");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(cmds.writeFile).toHaveBeenCalledWith(ID, {
      path: PATH,
      content: "if now >= exp:",
      base_hash: "h0",
    });
    expect(
      await screen.findByText("Saved (workspace revision 1)."),
    ).toBeInTheDocument();
    // The next save starts from the new hash.
    await user.type(editor, "!");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(cmds.writeFile).toHaveBeenLastCalledWith(
        ID,
        expect.objectContaining({ base_hash: "h1" }),
      ),
    );
  });

  it("does nothing when saving a file that has not changed", async () => {
    const user = userEvent.setup();
    const cmds = commands();
    mount(cmds);
    const editor = await openFile(user);
    editor.focus();
    await user.keyboard("{Control>}s{/Control}");
    expect(cmds.writeFile).not.toHaveBeenCalled();
    expect(screen.queryByText(/Saved \(workspace revision/)).toBeNull();
  });

  it("saves with Ctrl+S from the editor", async () => {
    const user = userEvent.setup();
    const cmds = commands();
    mount(cmds);
    const editor = await openFile(user);
    await user.type(editor, "x");
    await user.keyboard("{Control>}s{/Control}");
    expect(cmds.writeFile).toHaveBeenCalledTimes(1);
  });

  it("keeps the text and says why when a save is refused for another reason", async () => {
    const user = userEvent.setup();
    const cmds = commands({
      writeFile: vi.fn().mockRejectedValue(new ApiError(413, "file_too_large")),
    });
    mount(cmds);
    const editor = await openFile(user);
    await user.type(editor, "x");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "larger than 1 MiB",
    );
    expect(editor).toHaveValue("if now > exp:\nx");
  });

  it("asks before leaving unsaved changes", async () => {
    const user = userEvent.setup();
    mount(commands());
    const editor = await openFile(user);
    await user.type(editor, "x");
    await user.click(screen.getByRole("button", { name: "Back to files" }));
    expect(screen.getByText(/unsaved changes to/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Keep editing" }));
    expect(
      screen.getByRole("textbox", { name: `Editing ${PATH}` }),
    ).toHaveValue("if now > exp:\nx");
    await user.click(screen.getByRole("button", { name: "Back to files" }));
    await user.click(screen.getByRole("button", { name: "Discard changes" }));
    expect(screen.getByLabelText(/Open a file by path/)).toBeInTheDocument();
  });
});

describe("a save that conflicts", () => {
  const conflict = () =>
    new ApiError(409, "workspace_conflict", undefined, {
      author_of_actual: "agent",
      actual_hash: "hx",
    });

  async function conflicted(user: ReturnType<typeof userEvent.setup>) {
    const editor = await openFile(user);
    await user.clear(editor);
    await user.type(editor, "mine");
    await user.click(screen.getByRole("button", { name: "Save" }));
    return screen.findByRole("region", { name: "Resolve the conflict" });
  }

  function conflictCommands(overrides: Partial<AgentCommands> = {}) {
    return commands({
      readFile: vi
        .fn()
        .mockResolvedValueOnce(file("if now > exp:\n", "h0"))
        .mockResolvedValue(file("agent text\n", "hx", 3)),
      writeFile: vi
        .fn()
        .mockRejectedValueOnce(conflict())
        .mockResolvedValue({ path: PATH, sha256: "h9", revision: 4 }),
      ...overrides,
    });
  }

  it("shows base, yours and the workspace's version, and overwrites nothing", async () => {
    const user = userEvent.setup();
    const cmds = conflictCommands();
    mount(cmds);
    const region = await conflicted(user);
    expect(region).toHaveTextContent("by the agent");
    expect(
      within(region).getByRole("heading", { name: /^Base/ }).nextElementSibling,
    ).toHaveTextContent("if now > exp:");
    expect(
      within(region).getByRole("heading", { name: "Yours" }).nextElementSibling,
    ).toHaveTextContent("mine");
    expect(
      within(region).getByRole("heading", { name: "In the workspace now" })
        .nextElementSibling,
    ).toHaveTextContent("agent text");
    expect(cmds.writeFile).toHaveBeenCalledTimes(1);
  });

  it("keeps mine by saving over the version it just saw", async () => {
    const user = userEvent.setup();
    const cmds = conflictCommands();
    mount(cmds);
    await conflicted(user);
    await user.click(screen.getByRole("button", { name: "Keep mine" }));
    await waitFor(() =>
      expect(cmds.writeFile).toHaveBeenLastCalledWith(ID, {
        path: PATH,
        content: "mine",
        base_hash: "hx",
      }),
    );
    expect(
      await screen.findByText("Saved (workspace revision 4)."),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Resolve the conflict" }),
    ).toBeNull();
  });

  it("takes theirs and drops the unsaved text", async () => {
    const user = userEvent.setup();
    const cmds = conflictCommands();
    mount(cmds);
    await conflicted(user);
    await user.click(screen.getByRole("button", { name: "Take theirs" }));
    expect(
      await screen.findByRole("textbox", { name: `Editing ${PATH}` }),
    ).toHaveValue("agent text\n");
    expect(cmds.writeFile).toHaveBeenCalledTimes(1);
  });

  it("asks the agent to rebase, only when it is not working", async () => {
    const user = userEvent.setup();
    const cmds = conflictCommands();
    mount(cmds, view("idle"));
    await conflicted(user);
    await user.click(
      screen.getByRole("button", { name: "Ask agent to rebase" }),
    );
    expect(cmds.sendMessage).toHaveBeenCalledWith(
      ID,
      expect.stringContaining(`I changed ${PATH}`),
    );
    expect(
      await screen.findByRole("button", { name: "Asked the agent" }),
    ).toBeDisabled();
    cleanup();
    const busy = conflictCommands();
    mount(busy, view("running"));
    await conflicted(user);
    const button = screen.getByRole("button", { name: "Ask agent to rebase" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("title", expect.stringContaining("working"));
  });
});

describe("the agent changing a file that is open", () => {
  it("follows the agent silently when there are no unsaved edits", async () => {
    const user = userEvent.setup();
    const cmds = commands({
      readFile: vi
        .fn()
        .mockResolvedValueOnce(file("old\n", "h0", 0))
        .mockResolvedValue(file("agent version\n", "h2", 2)),
    });
    const { replace } = mount(cmds);
    const editor = await openFile(user);
    expect(editor).toHaveValue("old\n");
    replace(view("running", [{ revision: 2, author: "agent", paths: [PATH] }]));
    await waitFor(() => expect(editor).toHaveValue("agent version\n"));
    expect(
      screen.getByText("Reloaded: the agent changed this file (revision 2)."),
    ).toBeInTheDocument();
  });

  it("leaves unsaved edits alone and offers Reload or Compare", async () => {
    const user = userEvent.setup();
    const cmds = commands({
      readFile: vi
        .fn()
        .mockResolvedValueOnce(file("old\n", "h0", 0))
        .mockResolvedValue(file("agent version\n", "h2", 2)),
    });
    const { replace } = mount(cmds);
    const editor = await openFile(user);
    await user.type(editor, "mine");
    replace(view("running", [{ revision: 2, author: "agent", paths: [PATH] }]));
    expect(
      await screen.findByText(/The agent changed this file \(revision 2\)/),
    ).toBeInTheDocument();
    expect(editor).toHaveValue("old\nmine");
    await user.click(screen.getByRole("button", { name: "Compare" }));
    expect(
      await screen.findByRole("region", { name: "Resolve the conflict" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Take theirs" }));
    expect(
      await screen.findByRole("textbox", { name: `Editing ${PATH}` }),
    ).toHaveValue("agent version\n");
  });

  it("ignores the agent changing a different file, or its own earlier revisions", async () => {
    const user = userEvent.setup();
    const cmds = commands();
    const { replace } = mount(cmds);
    const editor = await openFile(user);
    await user.type(editor, "x");
    replace(
      view("running", [{ revision: 2, author: "agent", paths: ["other.py"] }]),
    );
    expect(screen.queryByText(/The agent changed this file/)).toBeNull();
    expect(cmds.readFile).toHaveBeenCalledTimes(1);
  });
});
