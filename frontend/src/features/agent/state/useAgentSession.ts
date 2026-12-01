import { useEffect, useState } from "react";
import { useAgentSessions } from "./agentSessionStore";
import {
  connectAgentSession,
  fetchEventsFromApi,
  type ConnectionStatus,
  type ConnectOptions,
} from "./sessionConnection";
import type { AgentViewModel } from "./viewModel";

export interface AgentSessionHandle {
  view: AgentViewModel | undefined;
  connection: ConnectionStatus;
}

/**
 * Follows one session while the component is mounted: its view and the state of its connection.
 * The options are dependencies of the connection, so pass stable references (module constants or
 * memoized values); new functions on every render would reconnect on every render.
 */
export function useAgentSession(
  sessionId: string | null,
  options: Partial<Omit<ConnectOptions, "sessionId" | "onStatus">> = {},
): AgentSessionHandle {
  const view = useAgentSessions((s) =>
    sessionId ? s.sessions[sessionId] : undefined,
  );
  const [connection, setConnection] = useState<ConnectionStatus>({
    state: "connecting",
    lastSeq: 0,
  });
  const { fetchEvents, eventSource, streamUrl, backoff } = options;
  useEffect(() => {
    if (!sessionId) return;
    const handle = connectAgentSession({
      sessionId,
      fetchEvents: fetchEvents ?? fetchEventsFromApi,
      eventSource,
      streamUrl,
      backoff,
      onStatus: setConnection,
    });
    return () => handle.close();
  }, [sessionId, fetchEvents, eventSource, streamUrl, backoff]);
  return { view, connection };
}
