import { useEffect, useState } from "react";
import type { AgentCommands } from "./commands";
import { AgentLog } from "./panel/AgentLog";
import { AgentPanel, agentStatusLabel } from "./panel/AgentPanel";
import { DiffReview } from "./panel/DiffReview";
import { useAgentSessions } from "./state/agentSessionStore";
import {
  connectAgentSession,
  fetchEventsFromApi,
} from "./state/sessionConnection";

/*
 * Everything here is loaded on demand, only when the address names an agent session, so the agent's
 * code (the reducer, markdown rendering, the review dialog) is not part of the first bundle. The
 * parts share one store: the connector fills it, the others read it.
 */

/** Keeps the session's view current while mounted. Renders nothing. */
export function AgentConnector({ sessionId }: { sessionId: string }) {
  useEffect(() => {
    const connection = connectAgentSession({
      sessionId,
      fetchEvents: fetchEventsFromApi,
      onStatus: (status) =>
        useAgentSessions.getState().setConnection(sessionId, status),
    });
    return () => connection.close();
  }, [sessionId]);
  return null;
}

export function AgentPanelSlot({
  sessionId,
  commands,
}: {
  sessionId: string;
  commands: AgentCommands;
}) {
  const view = useAgentSessions((s) => s.sessions[sessionId]);
  const connection = useAgentSessions((s) => s.connections[sessionId]) ?? {
    state: "connecting" as const,
    lastSeq: 0,
  };
  const [reviewing, setReviewing] = useState<string | null>(null);
  const diff = reviewing ? view?.diffs[reviewing] : undefined;
  return (
    <>
      <AgentPanel
        sessionId={sessionId}
        view={view}
        connection={connection}
        commands={commands}
        onReview={setReviewing}
      />
      <DiffReview
        open={reviewing !== null && diff !== undefined && !diff.decision}
        diff={diff}
        onClose={() => setReviewing(null)}
        onDecide={(answer) =>
          commands.decidePatch(sessionId, reviewing!, answer)
        }
      />
    </>
  );
}

export function AgentLogSlot({ sessionId }: { sessionId: string }) {
  const view = useAgentSessions((s) => s.sessions[sessionId]);
  return <AgentLog view={view} />;
}

export function AgentStatusSlot({ sessionId }: { sessionId: string }) {
  const view = useAgentSessions((s) => s.sessions[sessionId]);
  return <>{agentStatusLabel(view)}</>;
}
