import { act, render, screen, waitFor } from "@testing-library/react";
import { useMemo } from "react";
import { beforeEach, describe, expect, it } from "vitest";
import { FakeAgent } from "../fake/fakeAgent";
import type { AgentEvent } from "../protocol";
import { fakeEventSourceFor } from "../fake/fakeEventSource";
import { useAgentSessions } from "./agentSessionStore";
import { RECORDED } from "./fixtures";
import { selectPendingApprovals } from "./selectors";
import {
  connectAgentSession,
  type ConnectionStatus,
} from "./sessionConnection";
import { useAgentSession } from "./useAgentSession";

const happy = RECORDED["happy-path"]!;
const id = happy.session_id;
const instant = () => 0;

function wire(agent: FakeAgent) {
  const statuses: ConnectionStatus[] = [];
  const connection = connectAgentSession({
    sessionId: id,
    fetchEvents: async (_s, after, limit) => agent.eventsAfter(after, limit),
    eventSource: fakeEventSourceFor(agent),
    backoff: instant,
    onStatus: (s) => statuses.push(s),
  });
  return { connection, statuses };
}

const view = () => useAgentSessions.getState().sessions[id]!;
const settle = () =>
  act(async () => {
    await new Promise((r) => setTimeout(r, 5));
  });
const messageTexts = () =>
  Object.values(view().messages)
    .filter((m) => m.role === "assistant")
    .map((m) => m.text);

beforeEach(() => useAgentSessions.getState().clear());

describe("following a session's stream", () => {
  it("loads what exists, then applies live events", async () => {
    const agent = new FakeAgent(happy.events);
    agent.run(8);
    const { connection, statuses } = wire(agent);
    await connection.ready;
    await settle();
    expect(view().lastSeq).toBe(8);
    agent.run();
    await settle();
    expect(view().lastSeq).toBe(happy.events.at(-1)!.seq);
    expect(view().status).toBe("completed");
    expect(statuses.map((s) => s.state)).toContain("live");
    connection.close();
  });

  it("resumes after a mid-stream disconnect without duplicating text", async () => {
    const agent = new FakeAgent(happy.events);
    const { connection, statuses } = wire(agent);
    await connection.ready;
    agent.run(6); // the first message has streamed one delta
    await settle();
    const midText = messageTexts()[0];
    agent.disconnectAll(); // the network drops
    await settle();
    expect(statuses.map((s) => s.state)).toContain("reconnecting");
    agent.run(); // events arrive while the client is away or reconnecting
    await settle();
    expect(view().status).toBe("completed");
    const finalText = messageTexts()[0]!;
    expect(finalText.startsWith(midText!)).toBe(true);
    expect(finalText).toBe(
      (
        happy.events.find((e) => e.type === "message.completed")!.payload as {
          text: string;
        }
      ).text,
    );
    // The reconnect asked for events after the last one seen, not from the start.
    const resumed = agent.connections.at(-1)!;
    expect(
      Number(new URL(resumed, "http://x").searchParams.get("after")),
    ).toBeGreaterThan(0);
    expect(agent.connections.length).toBeGreaterThan(1);
    connection.close();
  });

  it("converges to the same view as one that never disconnected", async () => {
    const steady = new FakeAgent(happy.events);
    steady.run();
    const a = wire(steady);
    await a.connection.ready;
    await settle();
    const expected = view();
    a.connection.close();
    useAgentSessions.getState().clear();

    const flaky = new FakeAgent(happy.events);
    const b = wire(flaky);
    await b.connection.ready;
    for (let i = 0; i < 6; i++) {
      flaky.run(5);
      flaky.disconnectAll();
      await settle();
    }
    flaky.run();
    await settle();
    expect(view()).toEqual(expected);
    b.connection.close();
  });

  it("catches up from the stored events after a stream reset", async () => {
    const agent = new FakeAgent(happy.events);
    const { connection } = wire(agent);
    await connection.ready;
    agent.run(10);
    await settle();
    agent.reset("replay_limit");
    agent.run(); // events land while the client is resyncing
    await settle();
    await waitFor(() => expect(view().status).toBe("completed"));
    expect(view().resync).toBeNull();
    expect(view().lastSeq).toBe(happy.events.at(-1)!.seq);
    connection.close();
  });

  it("holds at each approval until it is answered, like the real loop", async () => {
    const agent = new FakeAgent(happy.events, { gateApprovals: true });
    const { connection } = wire(agent);
    await connection.ready;
    agent.run();
    await settle();
    expect(selectPendingApprovals(view()).map((a) => a.kind)).toEqual([
      "patch",
    ]);
    expect(view().status).toBe("waiting_approval");
    const gate = agent.waitingFor!;
    expect(agent.resolveApproval("not-it")).toBe(false);
    expect(agent.resolveApproval(gate)).toBe(true);
    agent.run();
    await settle();
    expect(agent.waitingFor).not.toBeNull(); // the second approval, for the command
    agent.resolveApproval(agent.waitingFor!);
    agent.run();
    await settle();
    expect(view().status).toBe("completed");
    connection.close();
  });

  it("preserves the catalogue and pending approval through reconnect and reset", async () => {
    const route: AgentEvent = {
      ...happy.events[0]!,
      seq: 3,
      turn: 1,
      type: "workflow.routed",
      payload: {
        workflow: "improve",
        mode: "act",
        tools: [{ id: "apply_patch", source: "builtin" }],
      },
    };
    const history = [
      ...happy.events.slice(0, 2),
      route,
      ...happy.events
        .slice(2)
        .map((event) => ({ ...event, seq: event.seq + 1 })),
    ];
    const agent = new FakeAgent(history, { gateApprovals: true });
    const { connection } = wire(agent);
    await connection.ready;
    await settle();
    agent.run();
    await waitFor(() => expect(view().status).toBe("waiting_approval"));
    const before = view();
    agent.disconnectAll();
    await settle();
    agent.reset("replay_limit");
    await waitFor(() => expect(view().resync).toBeNull());
    expect(view().workflows).toEqual(before.workflows);
    expect(
      view().timeline.filter(({ kind }) => kind === "workflow"),
    ).toHaveLength(1);
    expect(selectPendingApprovals(view())).toEqual(
      selectPendingApprovals(before),
    );
    connection.close();
  });

  it("stops applying events once closed", async () => {
    const agent = new FakeAgent(happy.events);
    const { connection } = wire(agent);
    await connection.ready;
    agent.run(5);
    await settle();
    connection.close();
    agent.run();
    await settle();
    expect(view().lastSeq).toBe(5);
  });
});

function Probe({ agent }: { agent: FakeAgent }) {
  // The hook reconnects when its options change, so they must be stable across renders.
  const options = useMemo(
    () => ({
      fetchEvents: async (_s: string, after: number, limit: number) =>
        agent.eventsAfter(after, limit),
      eventSource: fakeEventSourceFor(agent),
      backoff: instant,
    }),
    [agent],
  );
  const { view: v, connection } = useAgentSession(id, options);
  const text = Object.values(v?.messages ?? {})
    .filter((m) => m.role === "assistant")
    .map((m) => m.text)
    .join("|");
  return (
    <div>
      <p data-testid="conn">{connection.state}</p>
      <p data-testid="status">{v?.status ?? "none"}</p>
      <p data-testid="text">{text}</p>
    </div>
  );
}

describe("a component driven by the fake stream", () => {
  it("renders the session as events arrive, across a disconnect", async () => {
    const agent = new FakeAgent(happy.events);
    render(<Probe agent={agent} />);
    await waitFor(() =>
      expect(screen.getByTestId("conn").textContent).toBe("live"),
    );
    await act(async () => {
      agent.run(7);
    });
    await waitFor(() =>
      expect(screen.getByTestId("text").textContent).not.toBe(""),
    );
    await act(async () => {
      agent.disconnectAll();
      agent.run();
    });
    await waitFor(() =>
      expect(screen.getByTestId("status").textContent).toBe("completed"),
    );
    const completed = (
      happy.events.find((e) => e.type === "message.completed")!.payload as {
        text: string;
      }
    ).text;
    expect(screen.getByTestId("text").textContent).toContain(completed);
  });
});
