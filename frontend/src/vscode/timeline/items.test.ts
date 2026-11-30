import { describe, expect, it } from "vitest";
import {
  emptyView,
  type AgentViewModel,
} from "../../features/agent/state/viewModel";
import { entriesForFile, timelineSignature } from "./items";

const view = (): AgentViewModel => ({
  ...emptyView("s"),
  checkpoints: {
    cp1: { id: "cp1", label: "After applying 2 hunks", revision: 1, turn: 1 },
  },
  revisions: [
    {
      revision: 1,
      author: "agent",
      changedPaths: ["a.py", "b.py"],
      checkpointId: "cp1",
      at: 1000,
    },
    {
      revision: 2,
      author: "user",
      changedPaths: ["/a.py"],
      checkpointId: null,
    },
    {
      revision: 3,
      author: "agent",
      changedPaths: ["c.py"],
      checkpointId: "missing",
      at: 3000,
    },
  ],
});

describe("checkpoint timeline entries", () => {
  it("lists the revisions that touched the file, newest first, named by checkpoint or author", () => {
    const entries = entriesForFile(view(), "a.py", 5000);
    expect(
      entries.map((e) => [e.revision, e.label, e.checkpointId, e.timestamp]),
    ).toEqual([
      [2, "Your save", null, 5000],
      [1, "After applying 2 hunks", "cp1", 1000],
    ]);
    expect(entries[1].description).toBe("revision 1 · restore point");
    expect(entries[1].tooltip).toContain("Checkpoint: After applying 2 hunks");
  });

  it("matches paths with or without a leading slash and is empty for other files or no session", () => {
    expect(entriesForFile(view(), "/b.py", 0).map((e) => e.revision)).toEqual([
      1,
    ]);
    expect(entriesForFile(view(), "nope.py", 0)).toEqual([]);
    expect(entriesForFile(undefined, "a.py", 0)).toEqual([]);
  });

  it("finds the checkpoint by revision when the revision event did not name it", () => {
    const v = view();
    v.revisions[1] = { ...v.revisions[1], checkpointId: null };
    v.checkpoints = {
      ...v.checkpoints,
      cp2: { id: "cp2", label: "After your save", revision: 2, turn: 1 },
    };
    const [entry] = entriesForFile(v, "a.py", 0);
    expect(entry).toMatchObject({
      revision: 2,
      label: "After your save",
      checkpointId: "cp2",
    });
  });

  it("offers no restore for a revision whose checkpoint the session does not know", () => {
    expect(entriesForFile(view(), "c.py", 0)[0].checkpointId).toBeNull();
  });

  it("has a signature that moves with the revisions and checkpoints", () => {
    const a = view();
    expect(timelineSignature(a)).toBe(timelineSignature(view()));
    expect(
      timelineSignature({ ...a, revisions: a.revisions.slice(0, 2) }),
    ).not.toBe(timelineSignature(a));
    expect(timelineSignature(undefined)).toBe("");
  });
});
