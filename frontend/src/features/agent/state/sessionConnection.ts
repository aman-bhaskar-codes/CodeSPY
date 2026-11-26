import type { AgentEvent } from "../protocol";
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
  const response = await fetch(
    `/api/v1/agent-sessions/${sessionId}/events?after=${after}&limit=${limit}`,
    { credentials: "same-origin", redirect: "error" },
  );
  if (!response.ok)
    throw new Error("The session's events could not be loaded.");
  return ((await response.json()) as { items: AgentEvent[] }).items;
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
  const report = (state: ConnectionStatus["state"]) =>
    options.onStatus?.({ state, lastSeq: lastSeq() });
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

  const open = () => {
    if (closed) return;
    handle = openAgentStream({
      url: (after) => (options.streamUrl ?? defaultStreamUrl)(sessionId, after),
      after: lastSeq,
      eventSource: options.eventSource,
      backoff: options.backoff,
      onConnect: () => report("live"),
      onDisconnect: () => report("reconnecting"),
      onEvent: (event) => {
        store().apply(sessionId, [event]);
        if (event.type === "stream.reset" && !resyncing) void resync();
      },
    });
  };

  const resync = async () => {
    resyncing = true;
    handle?.close();
    handle = null;
    report("reconnecting");
    try {
      await catchUp();
    } finally {
      resyncing = false;
    }
    open();
  };

  report("connecting");
  const ready = catchUp().then(() => {
    open();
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
