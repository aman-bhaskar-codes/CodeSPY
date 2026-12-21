import {
  useEffect,
  useMemo,
  useState,
  type ComponentProps,
  type ReactNode,
} from "react";
import { Button } from "../../ui/Button";
import { InlineNotice } from "../../ui/InlineNotice";
import { showAgentSession } from "./agentLocation";
import {
  listAgentSessions,
  startAgentSession,
  type AgentCommands,
  type ModelProfile,
  type SessionSummary,
} from "./commands";
import { describeProblem } from "./errors";
import { TerminalPanel } from "../terminal/TerminalPanel";
import { agentProblems } from "./problems";
import { AgentLog } from "./panel/AgentLog";
import { AgentPanel, agentStatusLabel } from "./panel/AgentPanel";
import { useEvidenceMarkers } from "../source/evidenceMarkers";
import { markersOf } from "./panel/markers";
import { EvidenceView } from "./panel/EvidenceView";
import { DiffReview } from "./panel/DiffReview";
import listStyles from "./panel/AgentPanel.module.css";
import startStyles from "./slots.module.css";
import { useAgentSessions } from "./state/agentSessionStore";
import {
  connectAgentSession,
  fetchEventsFromApi,
  refreshSession,
} from "./state/sessionConnection";

/*
 * Everything here is loaded on demand, only when the address names an agent session (or a snapshot is
 * open and a session can be started), so the agent's code is not part of the first bundle. The parts
 * share one store: the connector fills it, the others read it.
 */

/** Keeps the session's view current while mounted, and shows its claims in the editor's gutter. Renders nothing. */
export function AgentConnector({ sessionId }: { sessionId: string }) {
  const view = useAgentSessions((s) => s.sessions[sessionId]);
  useEffect(() => {
    useEvidenceMarkers.getState().set(markersOf(view));
  }, [view]);
  useEffect(() => () => useEvidenceMarkers.getState().set([]), []);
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

/** When the server says the session moved on (409), reload what the client holds, then report it. */
function withRefresh(
  commands: AgentCommands,
  sessionId: string,
): AgentCommands {
  const guard =
    <A extends unknown[]>(run: (...args: A) => Promise<void>) =>
    async (...args: A) => {
      try {
        await run(...args);
      } catch (error) {
        if (describeProblem(error).stale) void refreshSession(sessionId);
        throw error;
      }
    };
  return {
    sendMessage: guard(commands.sendMessage),
    loadFrames: commands.loadFrames,
    answerApproval: guard(commands.answerApproval),
    decidePatch: guard(commands.decidePatch),
    interrupt: guard(commands.interrupt),
    setMode: guard(commands.setMode),
    setTakeOver: guard(commands.setTakeOver),
    restoreCheckpoint: guard(commands.restoreCheckpoint),
    readFile: commands.readFile,
    writeFile: commands.writeFile,
  };
}

export function AgentPanelSlot({
  sessionId,
  commands,
  onBack,
  workspaceActions,
  buildPreviewAvailable,
  composerLead,
}: {
  sessionId: string;
  commands: AgentCommands;
  onBack?: () => void;
  workspaceActions?: ComponentProps<typeof AgentPanel>["workspaceActions"];
  buildPreviewAvailable?: boolean;
  composerLead?: ReactNode;
}) {
  const view = useAgentSessions((s) => s.sessions[sessionId]);
  const connection = useAgentSessions((s) => s.connections[sessionId]) ?? {
    state: "connecting" as const,
    lastSeq: 0,
  };
  const safe = useMemo(
    () => withRefresh(commands, sessionId),
    [commands, sessionId],
  );
  const [reviewing, setReviewing] = useState<string | null>(null);
  const diff = reviewing ? view?.diffs[reviewing] : undefined;

  /**
   * Applying every hunk and rejecting the patch use the approval, which the server supports today;
   * applying only some hunks needs the patch route.
   */
  async function decide(answer: Parameters<AgentCommands["decidePatch"]>[2]) {
    const approval = Object.values(view?.approvals ?? {}).find(
      (a) =>
        a.kind === "patch" && a.ref === reviewing && a.status === "pending",
    );
    if (approval && (answer.decision === "reject" || !answer.hunks)) {
      await safe.answerApproval(sessionId, approval.id, {
        decision: answer.decision === "apply" ? "approved" : "rejected",
      });
      return;
    }
    await safe.decidePatch(sessionId, reviewing!, answer);
  }

  return (
    <>
      <AgentPanel
        sessionId={sessionId}
        view={view}
        connection={connection}
        commands={safe}
        onReview={setReviewing}
        onBack={onBack}
        workspaceActions={workspaceActions}
        buildPreviewAvailable={buildPreviewAvailable}
        composerLead={composerLead}
      />
      <DiffReview
        open={reviewing !== null && diff !== undefined && !diff.decision}
        diff={diff}
        onClose={() => setReviewing(null)}
        onDecide={decide}
      />
    </>
  );
}

export function AgentLogSlot({ sessionId }: { sessionId: string }) {
  const view = useAgentSessions((s) => s.sessions[sessionId]);
  return <AgentLog view={view} />;
}

/** The session's problems, for the Problems tab: failing tests, contradicted claims, failed tools. */
export function AgentProblemsSlot({ sessionId }: { sessionId: string }) {
  const view = useAgentSessions((s) => s.sessions[sessionId]);
  const problems = useMemo(() => agentProblems(view), [view]);
  if (problems.length === 0)
    return <p className="muted">The agent has reported no problems.</p>;
  return (
    <section aria-label="Agent problems">
      <h3>Agent ({problems.length})</h3>
      <ul>
        {problems.map((p) => (
          <li key={p.id}>
            {p.message}
            {p.path && (
              <span className="muted">
                {" "}
                {p.path}
                {p.line ? `:${p.line}` : ""}
              </span>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function AgentEvidenceSlot({ sessionId }: { sessionId: string }) {
  const view = useAgentSessions((s) => s.sessions[sessionId]);
  return <EvidenceView view={view} />;
}

export function AgentTerminalSlot({ sessionId }: { sessionId: string }) {
  return <TerminalPanel sessionId={sessionId} />;
}

export function AgentStatusSlot({ sessionId }: { sessionId: string }) {
  const view = useAgentSessions((s) => s.sessions[sessionId]);
  const connection = useAgentSessions((s) => s.connections[sessionId]);
  if (connection?.state === "closed" && connection.problem)
    return <>Unavailable</>;
  return <>{agentStatusLabel(view)}</>;
}

const PROFILES: { value: ModelProfile; label: string }[] = [
  { value: "agent", label: "Standard" },
  { value: "fast", label: "Fast" },
  { value: "deep", label: "Deep" },
];

/** Shown when a snapshot is open and no session is named: earlier sessions, and a way to start one. */
export function AgentStartSlot({
  csrf,
  repositoryId,
  snapshotId,
}: {
  csrf: string;
  repositoryId: string;
  snapshotId: string;
}) {
  const [pending, setPending] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [profile, setProfile] = useState<ModelProfile>("agent");
  const [mode, setMode] = useState<"plan" | "act">("act");
  const [sessions, setSessions] = useState<SessionSummary[] | null>(null);

  useEffect(() => {
    let current = true;
    listAgentSessions(repositoryId)
      .then((items) => current && setSessions(items))
      .catch(() => current && setSessions([])); // a server without the list simply shows none
    return () => {
      current = false;
    };
  }, [repositoryId]);

  async function start() {
    setPending(true);
    setProblem(null);
    try {
      const session = await startAgentSession(
        csrf,
        repositoryId,
        snapshotId,
        mode,
        undefined,
        profile,
      );
      showAgentSession(session.id);
    } catch (error) {
      setProblem(describeProblem(error).message);
    } finally {
      setPending(false);
    }
  }

  return (
    <section aria-label="Agent" className={startStyles.start}>
      <h2>Agent</h2>
      {sessions && sessions.length > 0 && (
        <div className={startStyles.sessions}>
          <h3>Sessions</h3>
          <ul aria-label="Sessions">
            {sessions.map((item) => (
              <li key={item.id}>
                <span>
                  {item.title}
                  <br />
                  <span className={listStyles.muted}>
                    {item.mode === "plan" ? "Plan" : "Act"} ·{" "}
                    {item.status.replace("_", " ")}
                  </span>
                </span>
                <Button
                  aria-label={`Open ${item.title}`}
                  onClick={() => showAgentSession(item.id)}
                >
                  Open
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className={startStyles.lead}>
        Start a session to ask the agent about this snapshot. It works in a
        sandbox copy, and every change and command waits for your approval.
      </p>
      <div className={startStyles.card}>
        <div className={startStyles.options}>
          <label>
            Model{" "}
            <select
              value={profile}
              onChange={(event) =>
                setProfile(event.target.value as ModelProfile)
              }
            >
              {PROFILES.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </select>
          </label>{" "}
          <label>
            Mode{" "}
            <select
              value={mode}
              onChange={(event) =>
                setMode(event.target.value as "plan" | "act")
              }
            >
              <option value="act">Act</option>
              <option value="plan">Plan</option>
            </select>
          </label>
        </div>
        {problem && <InlineNotice tone="danger">{problem}</InlineNotice>}
        <Button intent="primary" pending={pending} onClick={start}>
          Start agent session
        </Button>
      </div>
    </section>
  );
}
