import "@testing-library/jest-dom/vitest";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { describeProblem } from "./errors";
import { FakeAgent } from "./fake/fakeAgent";
import { fakeEventSourceFor } from "./fake/fakeEventSource";
import { AgentStartSlot } from "./slots";
import { useAgentSessions } from "./state/agentSessionStore";
import { RECORDED } from "./state/fixtures";
import {
  connectAgentSession,
  refreshSession,
  type ConnectionStatus,
} from "./state/sessionConnection";
import * as commands from "./commands";

const happy = RECORDED["happy-path"]!;
const id = happy.session_id;

beforeEach(() => useAgentSessions.getState().clear());
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("what a failed request means", () => {
  it.each([
    [401, "signed out", true, false],
    [403, "do not have access", true, false],
    [404, "no longer exists", true, false],
    [409, "moved on", false, true],
    [422, "did not accept", false, false],
    [500, "could not take", false, false],
  ])("%i is described and classified", (status, words, fatal, stale) => {
    const problem = describeProblem(new ApiError(status, "x"));
    expect(problem.message).toContain(words);
    expect(problem.fatal).toBe(fatal);
    expect(problem.stale).toBe(stale);
  });

  it("carries the wait a 429 asks for", () => {
    expect(describeProblem(new ApiError(429, "slow", 7))).toMatchObject({
      retryAfter: 7,
      fatal: false,
    });
    expect(describeProblem(new ApiError(429, "slow")).message).toContain(
      "a moment",
    );
    expect(describeProblem(new ApiError(429, "slow", 7)).message).toContain(
      "7 seconds",
    );
  });

  it("treats a network failure as retryable", () => {
    const problem = describeProblem(new TypeError("Failed to fetch"));
    expect(problem).toMatchObject({ fatal: false, stale: false });
    expect(problem.message).toContain("could not be reached");
  });
});

describe("reading Retry-After from a real response", () => {
  it("puts the seconds on the error", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ code: "rate_limited" }), {
          status: 429,
          headers: { "Retry-After": "12" },
        }),
      ),
    );
    const { request } = await import("../../api/client");
    await expect(request("/x")).rejects.toMatchObject({
      status: 429,
      retryAfter: 12,
    });
    vi.unstubAllGlobals();
  });
});

function wire(
  agent: FakeAgent,
  fetchEvents: Parameters<typeof connectAgentSession>[0]["fetchEvents"],
  statuses: ConnectionStatus[],
) {
  return connectAgentSession({
    sessionId: id,
    fetchEvents,
    eventSource: fakeEventSourceFor(agent),
    backoff: () => 0,
    onStatus: (s) => statuses.push(s),
  });
}
const settle = () =>
  act(async () => {
    await new Promise((r) => setTimeout(r, 10));
  });

describe("a connection that cannot recover", () => {
  it("closes with the reason when the first load is refused", async () => {
    const statuses: ConnectionStatus[] = [];
    const agent = new FakeAgent(happy.events);
    const connection = wire(
      agent,
      async () => {
        throw new ApiError(403, "forbidden");
      },
      statuses,
    );
    await connection.ready;
    const last = statuses.at(-1)!;
    expect(last.state).toBe("closed");
    expect(last.problem).toContain("do not have access");
    expect(agent.connections).toEqual([]); // the stream was never opened
  });

  it("stops reconnecting once a dropped stream is answered with 401", async () => {
    const statuses: ConnectionStatus[] = [];
    const agent = new FakeAgent(happy.events);
    let signedOut = false;
    const connection = wire(
      agent,
      async (_s, after, limit) => {
        if (signedOut) throw new ApiError(401, "unauthorized");
        return agent.eventsAfter(after, limit);
      },
      statuses,
    );
    await connection.ready;
    await settle();
    agent.run(5);
    await settle();
    signedOut = true;
    agent.disconnectAll();
    await settle();
    await settle();
    const opened = agent.connections.length;
    expect(statuses.at(-1)).toMatchObject({ state: "closed" });
    expect(statuses.at(-1)!.problem).toContain("signed out");
    await settle();
    expect(agent.connections.length).toBe(opened); // no more attempts
  });

  it("keeps retrying the first load while the server is unreachable", async () => {
    const statuses: ConnectionStatus[] = [];
    const agent = new FakeAgent(happy.events);
    agent.run(3);
    let failures = 2;
    const connection = wire(
      agent,
      async (_s, after, limit) => {
        if (failures-- > 0) throw new TypeError("Failed to fetch");
        return agent.eventsAfter(after, limit);
      },
      statuses,
    );
    await connection.ready;
    expect(useAgentSessions.getState().sessions[id]!.lastSeq).toBe(3);
    expect(statuses.map((s) => s.state)).toContain("reconnecting");
    connection.close();
  });
});

describe("private data", () => {
  it("is cleared when access is lost or the user changes", () => {
    useAgentSessions.getState().apply(id, happy.events);
    expect(Object.keys(useAgentSessions.getState().sessions)).toEqual([id]);
    window.dispatchEvent(new Event("codespy:private-data-clear"));
    expect(useAgentSessions.getState().sessions).toEqual({});
    expect(useAgentSessions.getState().connections).toEqual({});
  });

  it("is reloaded in full by a refresh after a 409", async () => {
    const agent = new FakeAgent(happy.events);
    agent.run(9);
    useAgentSessions.getState().apply(id, agent.delivered.slice(0, 4));
    agent.run();
    await refreshSession(id, async (_s, after, limit) =>
      agent.eventsAfter(after, limit),
    );
    expect(useAgentSessions.getState().sessions[id]!.lastSeq).toBe(
      happy.events.at(-1)!.seq,
    );
  });
});

describe("the create call", () => {
  it("refuses a response whose id is not a session id", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response(JSON.stringify({ id: "undefined" }), { status: 201 }),
        ),
    );
    await expect(
      commands.startAgentSession("tok", "r", "s"),
    ).rejects.toMatchObject({
      status: 502,
    });
    vi.unstubAllGlobals();
  });
});

describe("starting a session", () => {
  const props = { csrf: "tok", repositoryId: "r1", snapshotId: "s1" };

  it("opens the session named by the server in the address", async () => {
    const user = userEvent.setup();
    const start = vi
      .spyOn(commands, "startAgentSession")
      .mockResolvedValue({ id: "10000000-0000-4000-8000-0000000000d1" });
    const popped = vi.fn();
    window.addEventListener("popstate", popped);
    render(<AgentStartSlot {...props} />);
    await user.click(
      screen.getByRole("button", { name: "Start agent session" }),
    );
    await waitFor(() => expect(popped).toHaveBeenCalled());
    expect(start).toHaveBeenCalledWith(
      "tok",
      "r1",
      "s1",
      "act",
      undefined,
      "agent",
    );
    expect(new URL(window.location.href).searchParams.get("agent")).toBe(
      "10000000-0000-4000-8000-0000000000d1",
    );
    window.removeEventListener("popstate", popped);
    window.history.replaceState(null, "", "/");
  });

  it("says why it could not start, and lets the person try again", async () => {
    const user = userEvent.setup();
    vi.spyOn(commands, "startAgentSession").mockRejectedValue(
      new ApiError(429, "slow", 3),
    );
    render(<AgentStartSlot {...props} />);
    await user.click(
      screen.getByRole("button", { name: "Start agent session" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Try again in 3 seconds",
    );
    expect(
      screen.getByRole("button", { name: "Start agent session" }),
    ).toBeEnabled();
  });
});
