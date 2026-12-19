import { describe, expect, it } from "vitest";
import type { AgentEvent } from "../protocol";
import { RECORDED } from "./fixtures";
import { foldEvents, reduceAgentEvent } from "./reduceAgentEvent";
import {
  selectClaimsForFile,
  selectIsBusy,
  selectPendingApprovals,
  selectRunningTool,
  selectStreamingMessage,
  selectTurn,
} from "./selectors";
import { emptyView } from "./viewModel";

const names = Object.keys(RECORDED);

/** A small deterministic generator, so a failing trial can be replayed from its seed. */
function rng(seed: number) {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 2 ** 32;
  };
}

describe("folding the recorded sessions", () => {
  it("ends the happy path idle with everything decided", () => {
    const { session_id, events } = RECORDED["happy-path"]!;
    const view = foldEvents(session_id, events);
    expect(view.lastSeq).toBe(events.at(-1)!.seq);
    expect(view.status).toBe("completed");
    expect(Object.values(view.tools).every((t) => t.status === "ok")).toBe(
      true,
    );
    expect(Object.values(view.approvals).map((a) => a.status)).toEqual([
      "approved",
      "approved",
    ]);
    const [diff] = Object.values(view.diffs);
    expect(diff!.decision).toMatch(/applied/);
    expect(Object.values(view.tests)[0]!.passed).toBeGreaterThan(0);
    expect(Object.keys(view.claims).length).toBeGreaterThan(0);
    expect(view.revisions.length).toBe(1);
    expect(Object.keys(view.checkpoints).length).toBe(1);
    expect(view.limits?.steps_used).toBeGreaterThan(0);
    expect(selectPendingApprovals(view)).toEqual([]);
    expect(selectRunningTool(view)).toBeUndefined();
  });

  it("keeps tool output apart by stream and in order", () => {
    const { session_id, events } = RECORDED["happy-path"]!;
    const view = foldEvents(session_id, events);
    const run = Object.values(view.tools).find(
      (t) => t.stdout !== "" || t.stderr !== "",
    );
    expect(run).toBeDefined();
    const chunks = events.filter((e) => e.type === "tool.call.output");
    const expected = (stream: string) =>
      chunks
        .filter((c) => (c.payload as { stream: string }).stream === stream)
        .map((c) => (c.payload as { text: string }).text)
        .join("");
    expect(run!.stdout).toBe(expected("stdout"));
    expect(run!.stderr).toBe(expected("stderr"));
  });

  it("records a rejected patch as rejected and an expired or refused call as such", () => {
    const { session_id, events } = RECORDED["rejection"]!;
    const view = foldEvents(session_id, events);
    expect(Object.values(view.diffs)[0]!.decision).toBe("rejected");
    expect(Object.values(view.approvals).map((a) => a.status)).toContain(
      "rejected",
    );
    expect(Object.values(view.tools).some((t) => t.status === "denied")).toBe(
      true,
    );
  });

  it("shows a command that was lost as outcome unknown, with the error kept", () => {
    const { session_id, events } = RECORDED["crash-resume"]!;
    const view = foldEvents(session_id, events);
    expect(Object.values(view.tools)[0]!.status).toBe("outcome_unknown");
    expect(view.errors.map((e) => e.code).length).toBe(1);
    expect(view.status).toBe("idle");
  });

  it("lists the timeline once per item, in the order items first appeared", () => {
    const { session_id, events } = RECORDED["happy-path"]!;
    const view = foldEvents(session_id, events);
    const keys = view.timeline.map((i) => `${i.kind}:${i.id}`);
    expect(new Set(keys).size).toBe(keys.length);
    const seqs = view.timeline.map((i) => i.seq);
    expect([...seqs].sort((a, b) => a - b)).toEqual(seqs);
    expect(selectTurn(view, 1).length).toBeGreaterThan(0);
  });
});

describe("the reducer is idempotent and resumable", () => {
  it.each(names)(
    "%s: random duplication, replay from earlier points and cuts converge",
    (name) => {
      const { session_id, events } = RECORDED[name]!;
      const expected = foldEvents(session_id, events);
      for (let seed = 1; seed <= 200; seed++) {
        const random = rng(seed);
        let view = emptyView(session_id);
        let position = 0;
        while (position < events.length) {
          // Deliver a run of events, then "disconnect" and resume from an earlier or the same point.
          const run = 1 + Math.floor(random() * 6);
          for (const event of events.slice(position, position + run)) {
            view = reduceAgentEvent(view, event);
            if (random() < 0.3) view = reduceAgentEvent(view, event); // duplicated delivery
          }
          position = Math.min(events.length, position + run);
          const back = Math.floor(random() * 5);
          for (const event of events.slice(
            Math.max(0, position - back),
            position,
          )) {
            view = reduceAgentEvent(view, event); // the resume replays what was already seen
          }
        }
        expect(view, `seed ${seed}`).toEqual(expected);
      }
    },
  );

  it("returns the same object for an event it has already applied", () => {
    const { session_id, events } = RECORDED["happy-path"]!;
    const view = foldEvents(session_id, events);
    expect(reduceAgentEvent(view, events[3]!)).toBe(view);
  });

  it("converges when a message's deltas arrive out of order and the completed text follows", () => {
    const base = {
      v: 1 as const,
      session_id: "s",
      ts: "2026-01-01T00:00:00.000Z",
      turn: 1,
    };
    const delta = (seq: number, offset: number, text: string): AgentEvent => ({
      ...base,
      seq,
      type: "message.delta",
      payload: { message_id: "m1", offset, text },
    });
    const completed: AgentEvent = {
      ...base,
      seq: 5,
      type: "message.completed",
      payload: {
        message_id: "m1",
        text: "Hello, world",
        stop_reason: "end_turn",
      },
    };
    // Sequence order is kept (as on the wire), but the second delta's offset is ahead of the text held.
    const view = [
      delta(2, 0, "Hello"),
      delta(3, 7, "world"),
      delta(4, 5, ", "),
      completed,
    ].reduce(reduceAgentEvent, emptyView("s"));
    expect(view.messages["m1"]!.text).toBe("Hello, world");
    expect(view.messages["m1"]!.completed).toBe(true);
  });

  it("counts offsets in UTF-16 units and never doubles text a delta repeats", () => {
    const base = { v: 1 as const, session_id: "s", ts: "t", turn: 1 };
    const delta = (seq: number, offset: number, text: string): AgentEvent => ({
      ...base,
      seq,
      type: "message.delta",
      payload: { message_id: "m1", offset, text },
    });
    // "😀" is two UTF-16 units; the next delta overlaps the held text by one unit and carries "ab".
    const view = [delta(1, 0, "😀"), delta(2, 1, "\ude00ab")].reduce(
      reduceAgentEvent,
      emptyView("s"),
    );
    expect(view.messages["m1"]!.text).toBe("😀ab");
  });

  it("ignores events of a type it does not know but moves the sequence on", () => {
    const view = reduceAgentEvent(emptyView("s"), {
      v: 1,
      session_id: "s",
      seq: 7,
      type: "future.thing",
      ts: "t",
      turn: 2,
      payload: { anything: true },
    });
    expect(view.lastSeq).toBe(7);
    expect(view.turn).toBe(2);
    expect(view.timeline).toEqual([]);
  });

  it("flags a stream reset without moving the sequence", () => {
    const { session_id, events } = RECORDED["rejection"]!;
    const before = foldEvents(session_id, events.slice(0, 5));
    const after = reduceAgentEvent(before, {
      v: 1,
      session_id,
      seq: 0,
      type: "stream.reset",
      ts: "t",
      turn: 0,
      payload: { reason: "replay_limit" },
    });
    expect(after.resync).toBe("replay_limit");
    expect(after.lastSeq).toBe(before.lastSeq);
  });
});

describe("selectors", () => {
  it("reports what is waiting, running and streaming part way through", () => {
    const { session_id, events } = RECORDED["happy-path"]!;
    const waiting = foldEvents(session_id, events.slice(0, 15));
    expect(selectPendingApprovals(waiting).map((a) => a.kind)).toEqual([
      "patch",
    ]);
    expect(selectIsBusy(waiting)).toBe(true);
    const running = foldEvents(session_id, events.slice(0, 24));
    expect(selectRunningTool(running)?.id).toBeDefined();
    const streaming = foldEvents(session_id, events.slice(0, 6));
    expect(selectStreamingMessage(streaming)?.completed).toBe(false);
  });

  it("finds claims by the file their provenance points into", () => {
    const { session_id, events } = RECORDED["happy-path"]!;
    const view = foldEvents(session_id, events);
    const claim = Object.values(view.claims).find((c) =>
      (c.provenance ?? []).some((p) => "path" in p),
    );
    if (claim) {
      const path = (
        claim.provenance!.find((p) => "path" in p) as { path: string }
      ).path;
      expect(selectClaimsForFile(view, path).map((c) => c.claim_id)).toContain(
        claim.claim_id,
      );
    }
    expect(selectClaimsForFile(view, "no/such/file.py")).toEqual([]);
  });
});

it("updates one workflow row per turn and preserves the source of earlier calls", () => {
  const { session_id, events } = RECORDED["happy-path"]!;
  const sample = events.find((event) => event.type === "tool.call.proposed")!;
  const route: AgentEvent = {
    ...sample,
    seq: 1,
    turn: 1,
    type: "workflow.routed",
    payload: {
      mode: "plan",
      workflow: "improve",
      tools: [{ id: "mcp_get_evidence", source: "codespy_mcp" }],
    },
  };
  const call: AgentEvent = {
    ...sample,
    seq: 2,
    turn: 1,
    payload: {
      tool_call_id: "evidence",
      tool: "mcp_get_evidence",
      class: "read",
    },
  };
  const act: AgentEvent = {
    ...route,
    seq: 3,
    payload: {
      mode: "act",
      workflow: "improve",
      tools: [{ id: "apply_patch", source: "builtin" }],
    },
  };
  const next: AgentEvent = {
    ...route,
    seq: 4,
    turn: 2,
    payload: { mode: "act", workflow: "clarify", tools: [] },
  };
  const view = foldEvents(session_id, [route, call, act, act, next]);
  expect(view.timeline.filter(({ kind }) => kind === "workflow")).toHaveLength(
    2,
  );
  expect(view.workflows[1]).toEqual(act.payload);
  expect(view.workflows[2]).toEqual(next.payload);
  expect(view.tools.evidence?.source).toBe("codespy_mcp");
  expect(foldEvents(session_id, [call]).tools.evidence?.source).toBeUndefined();
});
