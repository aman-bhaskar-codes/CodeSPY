import type { AgentEvent } from "../protocol";
import { request } from "../../../api/client";
import { describeProblem } from "../errors";
import { useAgentSessions } from "./agentSessionStore";
import {
  openAgentStream,
  type EventSourceFactory,
  type StreamHandle,
} from "./sseClient";

export const EVENT_PAGE = 500;

export type FetchEvents = (
  sessionId: string,
  after: number,
  limit: number,
) => Promise<AgentEvent[]>;

export interface ConnectionStatus {
  state: "connecting" | "live" | "reconnecting" | "closed";
  /** Shown as "Reconnecting… (last event N)". */
  lastSeq: number;
  /** Why a closed connection will not come back (signed out, no access, session gone). */
  problem?: string;
}

export interface ConnectOptions {
  sessionId: string;
  fetchEvents: FetchEvents;
  eventSource?: EventSourceFactory;
  streamUrl?: (sessionId: string, after: number) => string;
  onStatus?: (status: ConnectionStatus) => void;
  backoff?: (attempt: number) => number;
}

export interface SessionConnection {
  close: () => void;
  /** Resolves after the first load of existing events, before the stream is live. */
  ready: Promise<void>;
}

const defaultStreamUrl = (sessionId: string, after: number) =>
  `/api/v1/agent-sessions/${sessionId}/stream?after=${after}`;

/** The default `fetchEvents`: one page of stored events from the server. */
export const fetchEventsFromApi: FetchEvents = async (
  sessionId,
  after,
  limit,
) => {
  const page = await request<{ items: AgentEvent[] }>(
    `/agent-sessions/${sessionId}/events?after=${after}&limit=${limit}`,
  );
  return page.items;
};

/**
 * Keeps one session's view current: loads the stored events, then follows the stream from the last
 * sequence. A `stream.reset` (the client fell too far behind) closes the stream, loads what was
 * missed in pages, and reconnects, so the view never needs a full reload.
 */
export function connectAgentSession(
  options: ConnectOptions,
): SessionConnection {
  const { sessionId, fetchEvents } = options;
  const store = useAgentSessions.getState;
  const lastSeq = () => store().sessions[sessionId]?.lastSeq ?? 0;
  const report = (state: ConnectionStatus["state"], problem?: string) =>
    options.onStatus?.({ state, lastSeq: lastSeq(), problem });
  const wait =
    options.backoff ??
    ((attempt: number) => Math.min(250 * 2 ** attempt, 8000));
  let closed = false;
  let handle: StreamHandle | null = null;
  let resyncing = false;

  const catchUp = async () => {
    for (;;) {
      const page = await fetchEvents(sessionId, lastSeq(), EVENT_PAGE);
      if (closed) return;
      store().apply(sessionId, page);
      if (page.length < EVENT_PAGE) break;
    }
    store().markSynced(sessionId);
  };

  /** Stops for good: the person is signed out, may not see the session, or it is gone. */
  const giveUp = (message: string) => {
    closed = true;
    handle?.close();
    handle = null;
    report("closed", message);
  };

  /**
   * A broken stream says nothing about why. One small request does: if the server answers 401, 403
   * or 404 the connection is closed with that reason instead of retrying forever.
   */
  const probe = async () => {
    try {
      await fetchEvents(sessionId, lastSeq(), 1);
    } catch (error) {
      const problem = describeProblem(error);
      if (problem.fatal && !closed) giveUp(problem.message);
    }
  };

  const open = () => {
    if (closed) return;
    handle = openAgentStream({
      url: (after) => (options.streamUrl ?? defaultStreamUrl)(sessionId, after),
      after: lastSeq,
      eventSource: options.eventSource,
      backoff: options.backoff,
      onConnect: () => report("live"),
      onDisconnect: () => {
        report("reconnecting");
        void probe();
      },
      onEvent: (event) => {
        store().apply(sessionId, [event]);
        if (event.type === "stream.reset" && !resyncing) void resync();
      },
    });
  };

  /** Loads what is stored, retrying while the server is unreachable, and stops on a fatal answer. */
  const load = async (): Promise<boolean> => {
    for (let attempt = 0; !closed; attempt++) {
      try {
        await catchUp();
        return !closed;
      } catch (error) {
        const problem = describeProblem(error);
        if (problem.fatal) {
          giveUp(problem.message);
          return false;
        }
        report("reconnecting");
        await new Promise((resolve) => setTimeout(resolve, wait(attempt)));
      }
    }
    return false;
  };

  const resync = async () => {
    resyncing = true;
    handle?.close();
    handle = null;
    report("reconnecting");
    try {
      if (await load()) open();
    } finally {
      resyncing = false;
    }
  };

  report("connecting");
  const ready = load().then((ok) => {
    if (ok) open();
  });

  return {
    ready,
    close() {
      closed = true;
      handle?.close();
      handle = null;
      report("closed");
    },
  };
}

/** Loads whatever the client missed, once, without touching the stream: used after a 409. */
export async function refreshSession(
  sessionId: string,
  fetchEvents: FetchEvents = fetchEventsFromApi,
): Promise<void> {
  const store = useAgentSessions.getState;
  for (;;) {
    const after = store().sessions[sessionId]?.lastSeq ?? 0;
    const page = await fetchEvents(sessionId, after, EVENT_PAGE);
    store().apply(sessionId, page);
    if (page.length < EVENT_PAGE) return;
  }
}
