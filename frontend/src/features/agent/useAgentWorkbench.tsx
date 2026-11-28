import {
  lazy,
  Suspense,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { OpenSourceContext, type OpenSource } from "./panel/openSource";
import { agentIdFromLocation, showAgentSession } from "./agentLocation";
import { createAgentCommands, type AgentCommands } from "./commands";

const Connector = lazy(() =>
  import("./slots").then((m) => ({ default: m.AgentConnector })),
);
const PanelSlot = lazy(() =>
  import("./slots").then((m) => ({ default: m.AgentPanelSlot })),
);
const LogSlot = lazy(() =>
  import("./slots").then((m) => ({ default: m.AgentLogSlot })),
);
const StartSlot = lazy(() =>
  import("./slots").then((m) => ({ default: m.AgentStartSlot })),
);
const ProblemsSlot = lazy(() =>
  import("./slots").then((m) => ({ default: m.AgentProblemsSlot })),
);
const EvidenceSlot = lazy(() =>
  import("./slots").then((m) => ({ default: m.AgentEvidenceSlot })),
);
const TerminalSlot = lazy(() =>
  import("./slots").then((m) => ({ default: m.AgentTerminalSlot })),
);
const StatusSlot = lazy(() =>
  import("./slots").then((m) => ({ default: m.AgentStatusSlot })),
);

export interface AgentSlots {
  /** The conversation, for the right-hand side bar. */
  panel: ReactNode;
  /** Command output, for the bottom panel. */
  log: ReactNode;
  /** The person's terminals in the session's sandbox, for the bottom panel; kept mounted so shells survive. */
  terminal?: ReactNode;
  /** Every claim of the session grouped by kind, for the bottom panel. */
  evidence?: ReactNode;
  /** What the session reported as wrong, for the Problems tab (empty when nothing is). */
  problems?: ReactNode;
  /** A short state ("Ready", "Waiting for your approval") for the status bar. */
  statusLabel: ReactNode;
  /** Keeps the session current; render it once, anywhere, whether or not the panel is shown. */
  connector: ReactNode;
}

/**
 * What the workbench needs to show the agent: the session named in the address (`?agent=<id>`, an
 * identifier only), or an offer to start one when a snapshot is open, or nothing. Only this small file is in the first bundle; the panel, the
 * stream client, markdown and the review dialog load when a session is named.
 */
export function useAgentWorkbench(
  csrf: string | undefined,
  snapshot: {
    repositoryId?: string;
    snapshotId?: string | null;
    /** Opens a path of the snapshot at a line, so a claim can show its source. */
    openSource?: OpenSource;
  } = {},
  commandsOverride?: AgentCommands,
): AgentSlots | undefined {
  const [sessionId, setSessionId] = useState(() => agentIdFromLocation());
  useEffect(() => {
    const update = () => setSessionId(agentIdFromLocation());
    window.addEventListener("popstate", update);
    window.addEventListener("hashchange", update);
    return () => {
      window.removeEventListener("popstate", update);
      window.removeEventListener("hashchange", update);
    };
  }, []);
  const commands = useMemo(
    () => commandsOverride ?? (csrf ? createAgentCommands(csrf) : undefined),
    [commandsOverride, csrf],
  );
  if (!csrf || !commands) return undefined;
  if (!sessionId) {
    // No session yet: offer to start one when a snapshot is open.
    if (!snapshot.repositoryId || !snapshot.snapshotId) return undefined;
    return {
      connector: null,
      panel: (
        <Suspense fallback={<p role="status">Loading the agent…</p>}>
          <StartSlot
            csrf={csrf}
            repositoryId={snapshot.repositoryId}
            snapshotId={snapshot.snapshotId}
          />
        </Suspense>
      ),
      log: <p>No agent session is open.</p>,
      statusLabel: "No session",
    };
  }
  const loading = <p role="status">Loading the agent…</p>;
  return {
    connector: (
      <Suspense fallback={null}>
        <Connector sessionId={sessionId} />
      </Suspense>
    ),
    terminal: (
      <Suspense fallback={loading}>
        <TerminalSlot sessionId={sessionId} />
      </Suspense>
    ),
    evidence: (
      <OpenSourceContext value={snapshot.openSource}>
        <Suspense fallback={loading}>
          <EvidenceSlot sessionId={sessionId} />
        </Suspense>
      </OpenSourceContext>
    ),
    panel: (
      <OpenSourceContext value={snapshot.openSource}>
        <Suspense fallback={loading}>
          <PanelSlot
            sessionId={sessionId}
            commands={commands}
            onBack={
              snapshot.repositoryId && snapshot.snapshotId
                ? () => showAgentSession(null)
                : undefined
            }
          />
        </Suspense>
      </OpenSourceContext>
    ),
    log: (
      <Suspense fallback={loading}>
        <LogSlot sessionId={sessionId} />
      </Suspense>
    ),
    problems: (
      <Suspense fallback={null}>
        <ProblemsSlot sessionId={sessionId} />
      </Suspense>
    ),
    statusLabel: (
      <Suspense fallback="Connecting">
        <StatusSlot sessionId={sessionId} />
      </Suspense>
    ),
  };
}
