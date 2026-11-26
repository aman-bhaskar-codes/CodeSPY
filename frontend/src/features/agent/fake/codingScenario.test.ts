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
});
