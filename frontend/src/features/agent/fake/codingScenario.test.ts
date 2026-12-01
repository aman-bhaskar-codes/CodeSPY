import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020";
import { describe, expect, it } from "vitest";
import { foldEvents } from "../state/reduceAgentEvent";
import { CodingScenario, ScenarioRefusal } from "./codingScenario";

const here = dirname(fileURLToPath(import.meta.url));
const schema = JSON.parse(
  readFileSync(
    resolve(here, "../../../../../docs/contracts/AgentEventV1.schema.json"),
    "utf8",
  ),
);
const ajv = new Ajv2020({ strict: false, allErrors: true });
ajv.addKeyword("discriminator");
const envelope = ajv.compile({ ...schema.envelope, $defs: schema.$defs });
const payloads = new Map(
  Object.entries(schema.payloads).map(([type, body]) => [
    type,
    ajv.compile({ ...(body as object), $defs: schema.$defs }),
  ]),
);

const ID = "10000000-0000-4000-8000-0000000000a1";
const view = (s: CodingScenario) => foldEvents(ID, s.agent.delivered);

function start() {
  const s = new CodingScenario(ID);
  s.agent.run(); // session.created
  return s;
}
const asked = (s: CodingScenario) => {
  s.sendMessage("fix the failing test", "k1");
  s.agent.run();
};

describe("the coding scenario", () => {
  it("walks the whole script when the person approves two of three hunks and chooses always allow", () => {
    const s = start();
    asked(s);
    let v = view(s);
    expect(v.status).toBe("waiting_approval");
    expect(
      Object.values(v.diffs)[0]!.files.flatMap((f) => f.hunks ?? []),
    ).toHaveLength(3);

    s.decidePatch("patch1", { decision: "apply", hunks: ["h1", "h2"] });
    s.agent.run();
    v = view(s);
    expect(v.diffs["patch1"]!.decision).toBe("partially_applied");
    expect(v.diffs["patch1"]!.hunksApplied).toEqual(["h1", "h2"]);
    expect(Object.values(v.approvals).at(-1)).toMatchObject({
      kind: "tool_call",
      status: "pending",
    });

    s.resolveApproval("a2", {
      decision: "approved",
      scope: "session_rule",
      rule: "run_tests *",
    });
    s.agent.run();
    v = view(s);
    expect(Object.values(v.tests)[0]).toMatchObject({ failed: 1, passed: 11 });
    expect(v.tools["tc4"]!.stdout).toContain("FAIL  test_token_expiry");
    expect(v.approvals["a2"]).toMatchObject({
      scope: "session_rule",
      rule: "run_tests *",
    });
    expect(v.status).toBe("waiting_approval"); // the second patch

    s.decidePatch("patch2", { decision: "apply" });
    s.agent.run(); // the second test run needs no approval: the rule covers it
    v = view(s);
    expect(Object.keys(v.approvals)).toEqual(["a1", "a2", "a3"]);
    expect(Object.values(v.tests).map((t) => t.failed)).toEqual([1, 0]);
    expect(Object.keys(v.claims)).toEqual(["c1", "c2"]);
    expect(v.status).toBe("idle");
    expect(v.revisions.map((r) => r.revision)).toEqual([1, 2]);
    const last = Object.values(v.messages).at(-1)!;
    expect(last.claimIds).toEqual(["c1", "c2"]);
  });

  it("asks again for the second test run when the first was allowed once", () => {
    const s = start();
    asked(s);
    s.decidePatch("patch1", { decision: "apply", hunks: ["h1"] });
    s.agent.run();
    s.resolveApproval("a2", { decision: "approved" });
    s.agent.run();
    s.decidePatch("patch2", { decision: "apply" });
    s.agent.run();
    expect(view(s).approvals["a4"]).toMatchObject({
      kind: "tool_call",
      status: "pending",
    });
    expect(view(s).status).toBe("waiting_approval");
  });

  it("changes nothing when the first patch is rejected", () => {
    const s = start();
    asked(s);
    s.decidePatch("patch1", { decision: "reject" });
    s.agent.run();
    const v = view(s);
    expect(v.diffs["patch1"]!.decision).toBe("rejected");
    expect(v.revisions).toEqual([]);
    expect(v.tools["tc3"]!.status).toBe("denied");
    expect(v.status).toBe("idle");
  });

  it("does not run the tests when the command is denied", () => {
    const s = start();
    asked(s);
    s.decidePatch("patch1", { decision: "apply" });
    s.agent.run();
    s.resolveApproval("a2", { decision: "rejected" });
    s.agent.run();
    const v = view(s);
    expect(v.tools["tc4"]!.status).toBe("denied");
    expect(v.tests).toEqual({});
    expect(v.status).toBe("idle");
  });

  it("refuses what the session cannot take now", () => {
    const s = start();
    asked(s);
    expect(() => s.sendMessage("again", "k2")).toThrow(ScenarioRefusal);
    expect(() => s.resolveApproval("nope", { decision: "approved" })).toThrow(
      ScenarioRefusal,
    );
    expect(() => s.decidePatch("patch9", { decision: "apply" })).toThrow(
      ScenarioRefusal,
    );
    expect(s.sendMessage("fix the failing test", "k1")).toMatchObject({
      turn: 1,
    }); // a repeat is the same message
    expect(
      view(s).timeline.filter((i) => i.kind === "message" && i.id === "u1"),
    ).toHaveLength(1);
  });

  it("stops where it is on interrupt and drops what had not gone out", () => {
    const s = start();
    s.sendMessage("fix the failing test", "k1");
    s.agent.run(4);
    s.interrupt();
    s.agent.run();
    const v = view(s);
    expect(v.status).toBe("interrupted");
    expect(Object.values(v.approvals)).toEqual([]);
  });

  it("emits only events the protocol schema accepts, in sequence", () => {
    const s = start();
    asked(s);
    s.decidePatch("patch1", { decision: "apply", hunks: ["h1", "h2"] });
    s.agent.run();
    s.resolveApproval("a2", { decision: "approved", scope: "session_rule" });
    s.agent.run();
    s.decidePatch("patch2", { decision: "apply" });
    s.agent.run();
    const events = s.agent.delivered;
    expect(events.length).toBeGreaterThan(60);
    events.forEach((event, i) => {
      expect(event.seq).toBe(i + 1);
      expect(envelope(event), JSON.stringify(envelope.errors)).toBe(true);
      const check = payloads.get(event.type)!;
      expect(
        check(event.payload),
        `${event.type} ${JSON.stringify(check.errors)}`,
      ).toBe(true);
    });
  });

  describe("checkpoints", () => {
    const patched = () => {
      const s = start();
      asked(s);
      s.decidePatch("patch1", { decision: "apply", hunks: ["h1", "h2"] });
      s.agent.run();
      s.resolveApproval("a2", { decision: "approved" });
      s.agent.run();
      s.decidePatch("patch2", { decision: "apply" });
      s.agent.run();
      s.resolveApproval("a4", { decision: "approved" });
      s.agent.run();
      return s;
    };
    const types = (s: CodingScenario, from: number) =>
      s.agent.delivered.slice(from).map((e) => e.type);

    it("creates a checkpoint right after each applied patch's revision event", () => {
      const s = patched();
      const events = s.agent.delivered;
      const at = events.findIndex((e) => e.type === "checkpoint.created");
      expect(events[at - 1]).toMatchObject({
        type: "workspace.revision",
        payload: { revision: 1, checkpoint_id: "cp1" },
      });
      expect(events[at]!.payload).toEqual({
        checkpoint_id: "cp1",
        label: "After applying 2 hunk(s)",
        revision: 1,
        turn: 1,
      });
      const v = view(s);
      expect(Object.keys(v.checkpoints)).toEqual(["cp1", "cp2"]);
      expect(v.status).toBe("idle");
    });

    it("creates no checkpoint when nothing is applied", () => {
      const s = start();
      asked(s);
      s.decidePatch("patch1", { decision: "reject" });
      s.agent.run();
      expect(view(s).checkpoints).toEqual({});
    });

    it("restores files with a user revision listing the files changed afterwards", () => {
      const s = patched();
      const from = s.agent.delivered.length;
      s.restoreCheckpoint("cp1", "files");
      s.agent.run();
      expect(types(s, from)).toEqual([
        "checkpoint.restored",
        "workspace.revision",
      ]);
      expect(s.agent.delivered.at(-1)!.payload).toEqual({
        revision: 3,
        author: "user",
        changed_paths: [FILES_TOKENS],
        checkpoint_id: null,
      });
      expect(view(s).checkpoints["cp1"]!.restored).toBe("files");
    });

    it("restores both like files, and conversation without a revision", () => {
      const s = patched();
      let from = s.agent.delivered.length;
      s.restoreCheckpoint("cp1", "both");
      s.agent.run();
      expect(types(s, from)).toEqual([
        "checkpoint.restored",
        "workspace.revision",
      ]);
      from = s.agent.delivered.length;
      s.restoreCheckpoint("cp2", "conversation");
      s.agent.run();
      expect(types(s, from)).toEqual(["checkpoint.restored"]);
    });

    it("refuses an unknown checkpoint and a restore while running", () => {
      const s = patched();
      expect(() => s.restoreCheckpoint("cp9", "files")).toThrow(
        expect.objectContaining({ status: 404, code: "checkpoint_not_found" }),
      );
      s.sendMessage("again", "k2");
      s.agent.run();
      expect(view(s).status).toBe("waiting_approval");
      expect(() => s.restoreCheckpoint("cp1", "files")).toThrow(
        expect.objectContaining({ status: 409, code: "invalid_transition" }),
      );
    });

    it("lets a later message replay after a restore, and validates every event", () => {
      const s = patched();
      s.restoreCheckpoint("cp1", "both");
      s.agent.run();
      s.sendMessage("try again", "k2");
      s.agent.run();
      expect(view(s).status).toBe("waiting_approval");
      s.agent.delivered.forEach((event) => {
        expect(envelope(event), JSON.stringify(envelope.errors)).toBe(true);
        const check = payloads.get(event.type)!;
        expect(
          check(event.payload),
          `${event.type} ${JSON.stringify(check.errors)}`,
        ).toBe(true);
      });
    });
  });

  describe("workspace files", () => {
    it("applies only the approved hunks to the virtual files, as the agent", () => {
      const s = start();
      asked(s);
      expect(s.workspace.peek("backend/app/auth.py")).toContain(
        "if now > exp:",
      );
      s.decidePatch("patch1", { decision: "apply", hunks: ["h1"] });
      s.agent.run();
      const auth = s.workspace.peek("backend/app/auth.py")!;
      expect(auth).toContain("if now >= exp:");
      expect(auth).toContain("return age > limit");
      expect(s.workspace.peek("backend/app/tokens.py")).toContain(
        "ttl = base - 1",
      );
      expect(s.workspace.authorOf("backend/app/auth.py")).toBe("agent");
      expect(s.workspace.authorOf("backend/app/tokens.py")).toBe("user");
      expect(s.readFile("backend/app/auth.py").revision).toBe(1);
      s.resolveApproval("a2", { decision: "approved" });
      s.agent.run();
      s.decidePatch("patch2", { decision: "apply" });
      s.agent.run();
      expect(s.workspace.peek("backend/app/tokens.py")).toContain(
        "ttl = base\n",
      );
      expect(s.workspace.peek("backend/app/auth.py")).toContain(
        "return age > limit",
      );
      expect(s.readFile("backend/app/tokens.py").revision).toBe(2);
    });

    it("keeps revisions consistent between agent patches and user saves and validates every event", () => {
      const s = start();
      asked(s);
      s.decidePatch("patch1", { decision: "apply" });
      s.agent.run();
      const auth = s.readFile("backend/app/auth.py");
      expect(auth.content).toContain("return age >= limit");
      s.saveFile("backend/app/auth.py", auth.content + "# note\n", auth.sha256);
      expect(() =>
        s.saveFile("backend/app/auth.py", "stale", auth.sha256),
      ).toThrow(expect.objectContaining({ status: 409 }));
      s.agent.run();
      const revisions = s.agent.delivered
        .filter((e) => e.type === "workspace.revision")
        .map((e) => (e.payload as { revision: number }).revision);
      expect(revisions).toEqual([1, 2]);
      expect(
        s.agent.delivered.find((e) => e.type === "workspace.conflict")!.payload,
      ).toMatchObject({ author_of_actual: "user" });
      s.agent.delivered.forEach((event) => {
        expect(envelope(event), JSON.stringify(envelope.errors)).toBe(true);
        const check = payloads.get(event.type)!;
        expect(
          check(event.payload),
          `${event.type} ${JSON.stringify(check.errors)}`,
        ).toBe(true);
      });
    });
  });

  describe("modes", () => {
    it("changes mode when idle and refuses while running", () => {
      const s = start();
      s.setMode("plan");
      s.agent.run();
      expect(view(s).mode).toBe("plan");
      s.setMode("act");
      asked(s);
      expect(() => s.setMode("plan")).toThrow(
        expect.objectContaining({ status: 409, code: "invalid_transition" }),
      );
    });
  });
});

const FILES_TOKENS = "backend/app/tokens.py";
