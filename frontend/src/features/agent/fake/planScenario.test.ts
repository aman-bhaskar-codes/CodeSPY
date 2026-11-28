import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020";
import { describe, expect, it } from "vitest";
import { foldEvents } from "../state/reduceAgentEvent";
import { CodingScenario } from "./codingScenario";
import { scenarioSessionId, sessionTitle } from "./planScenario";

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

const ID = scenarioSessionId(2);
const view = (s: CodingScenario) => foldEvents(ID, s.agent.delivered);

function planned() {
  const s = new CodingScenario(ID, { mode: "plan" });
  s.agent.run();
  s.sendMessage("fix the failing test", "k1");
  s.agent.run();
  return s;
}

describe("plan mode", () => {
  it("proposes a plan and asks for approval without a patch or command", () => {
    const s = planned();
    const types = s.agent.delivered.map((e) => e.type);
    expect(types).not.toContain("diff.proposed");
    expect(
      s.agent.delivered.filter((e) => e.type === "tool.call.proposed"),
    ).toHaveLength(2);
    expect(
      s.agent.delivered
        .filter((e) => e.type === "tool.call.proposed")
        .map((e) => (e.payload as { tool: string }).tool),
    ).toEqual(["read_file", "read_file"]);
    const plan = s.agent.delivered.find((e) => e.type === "plan.proposed")!;
    expect(plan.payload).toMatchObject({
      plan_id: "p1",
      requires_approval: true,
    });
    expect((plan.payload as { steps: unknown[] }).steps).toHaveLength(3);
    expect(
      s.agent.delivered.find((e) => e.type === "approval.requested")!.payload,
    ).toMatchObject({ subject: { kind: "plan", ref: "p1" } });
    const v = view(s);
    expect(v.status).toBe("waiting_approval");
    expect(v.mode).toBe("plan");
  });

  it("switches to act mode and idles when the plan is approved", () => {
    const s = planned();
    s.resolveApproval("a1", { decision: "approved" });
    s.agent.run();
    const v = view(s);
    expect(v.mode).toBe("act");
    expect(v.plans["p1"]!.decision).toBe("approved");
    expect(v.status).toBe("idle");
    expect(Object.values(v.messages).at(-1)!.text).toBe(
      "Plan approved. Switching to act mode.",
    );
    expect(s.summary().mode).toBe("act");
  });

  it("idles and stays in plan mode when the plan is rejected", () => {
    const s = planned();
    s.resolveApproval("a1", { decision: "rejected" });
    s.agent.run();
    const v = view(s);
    expect(v.plans["p1"]!.decision).toBe("rejected");
    expect(v.mode).toBe("plan");
    expect(v.status).toBe("idle");
    expect(Object.values(v.messages).at(-1)!.text).toBe(
      "Understood. I will not proceed.",
    );
  });

  it("emits only events the protocol schema accepts", () => {
    const s = planned();
    s.resolveApproval("a1", { decision: "approved" });
    s.agent.run();
    s.sendMessage("now do it", "k2");
    s.agent.run();
    s.agent.delivered.forEach((event, i) => {
      expect(event.seq).toBe(i + 1);
      expect(envelope(event), JSON.stringify(envelope.errors)).toBe(true);
      const check = payloads.get(event.type)!;
      expect(
        check(event.payload),
        `${event.type} ${JSON.stringify(check.errors)}`,
      ).toBe(true);
    });
    expect(view(s).diffs["patch1"]).toBeDefined(); // act mode patches after approval
  });
});

describe("session summary helpers", () => {
  it("titles a session from its first message", () => {
    expect(sessionTitle(null)).toBe("New session");
    expect(sessionTitle("x".repeat(80))).toHaveLength(60);
    const s = planned();
    expect(s.summary()).toMatchObject({
      id: ID,
      status: "waiting_approval",
      mode: "plan",
      title: "fix the failing test",
      cost_micros_settled: 0,
    });
  });

  it("makes deterministic uuid-shaped ids", () => {
    expect(scenarioSessionId(3)).toBe("10000000-0000-4000-8000-0000000000c3");
    expect(scenarioSessionId(10)).toMatch(/^[0-9a-f-]{36}$/);
  });
});
