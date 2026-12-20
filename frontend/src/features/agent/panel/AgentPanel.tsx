import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { describeProblem } from "../errors";
import {
  changedPaths,
  WorkspaceFilesDialog,
} from "../files/WorkspaceFilesDialog";
import { selectPendingApprovals } from "../state/selectors";
import { Button } from "../../../ui/Button";
import { InlineNotice } from "../../../ui/InlineNotice";
import type { AgentCommands } from "../commands";
import type { ConnectionStatus } from "../state/sessionConnection";
import type { AgentViewModel } from "../state/viewModel";
import {
  Filmstrip,
  TaskListCard,
  WalkthroughCard,
  walkthroughFor,
} from "./artifactCards";
import {
  ApprovalCard,
  ApprovalQueue,
  DiffCard,
  ErrorCard,
  MessageItem,
  PlanCard,
  TestCard,
  ToolCard,
  WorkflowCard,
} from "./cards";
import { CheckpointCard } from "./Checkpoints";
import { Composer } from "./Composer";
import styles from "./AgentPanel.module.css";

const STATUS_WORDS: Record<string, string> = {
  idle: "Ready",
  running: "Working",
  waiting_approval: "Waiting for your approval",
  interrupted: "Stopped",
  completed: "Finished",
  failed: "Failed",
  cancelled: "Cancelled",
};

export function agentStatusLabel(view: AgentViewModel | undefined): string {
  return view ? (STATUS_WORDS[view.status] ?? view.status) : "Connecting";
}

function money(micros: number): string {
  return `$${(micros / 1_000_000).toFixed(2)}`;
}

interface Props {
  sessionId: string;
  view: AgentViewModel | undefined;
  connection: ConnectionStatus;
  commands: AgentCommands;
  onReview: (patchId: string) => void;
  /** Leave this session for the sessions list, when there is one to go to. */
  onBack?: () => void;
  buildPreviewAvailable?: boolean;
  workspaceActions?: ReadonlyArray<{
    label: string;
    run: () => PromiseLike<unknown>;
  }>;
}

/** The agent beside the code: the conversation as a timeline of messages and cards, and the message box. */
export function AgentPanel({
  sessionId,
  view,
  connection,
  commands,
  onReview,
  onBack,
  buildPreviewAvailable,
  workspaceActions,
}: Props) {
  const logRef = useRef<HTMLOListElement>(null);
  const items = view?.timeline.length ?? 0;
  const lastText = view ? Object.values(view.messages).at(-1)?.text.length : 0;
  useEffect(() => {
    const el = logRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [items, lastText]);

  const status = view?.status ?? "idle";
  const running = status === "running";
  const over =
    status === "completed" || status === "failed" || status === "cancelled";
  const unreachable = connection.state === "closed" && connection.problem;
  const closedReason = unreachable
    ? "This session cannot be reached."
    : over
      ? "This session has ended."
      : status === "waiting_approval"
        ? "Answer the approval above, or stop the agent."
        : running
          ? "The agent is working. Stop it to send a new message."
          : null;

  const [filesOpen, setFilesOpen] = useState(false);
  const fileCount = changedPaths(view).length;
  const planMode = view?.mode === "plan";
  const canSwitch = status === "idle" || status === "interrupted";
  const [modeProblem, setModeProblem] = useState<string | null>(null);
  const [workspaceProblem, setWorkspaceProblem] = useState<string | null>(null);
  async function switchMode(mode: "plan" | "act") {
    if (mode === view?.mode) return;
    setModeProblem(null);
    try {
      await commands.setMode(sessionId, mode);
    } catch (error) {
      setModeProblem(describeProblem(error).message);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLElement>) {
    if (event.key !== "Escape" || !running || event.defaultPrevented) return;
    event.preventDefault();
    void commands.interrupt(sessionId);
  }

  return (
    <section
      className={styles.panel}
      aria-label="Agent conversation"
      onKeyDown={onKeyDown}
    >
      <header className={styles.header}>
        <h2 className={styles.title}>Agent</h2>
        <div role="group" aria-label="Mode" className={styles.modes}>
          {(["plan", "act"] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              className={styles.mode}
              aria-pressed={view?.mode === mode}
              disabled={!canSwitch && view?.mode !== mode}
              title={
                canSwitch || view?.mode === mode
                  ? undefined
                  : "The mode changes only between turns."
              }
              onClick={() => void switchMode(mode)}
            >
              {mode === "plan" ? "Plan" : "Act"}
            </button>
          ))}
        </div>
        <Button onClick={() => setFilesOpen(true)} aria-label="Workspace files">
          Files{fileCount > 0 ? ` (${fileCount})` : ""}
        </Button>
        {onBack && (
          <Button onClick={onBack} aria-label="Back to sessions">
            Sessions
          </Button>
        )}
        <p role="status" className={styles.status}>
          {agentStatusLabel(view)}
        </p>
        {view?.limits && (
          <p className={styles.muted}>
            <meter
              aria-label="Budget used"
              min={0}
              max={view.limits.cost_micros_limit}
              value={view.limits.cost_micros_settled}
            />{" "}
            {money(view.limits.cost_micros_settled)} of{" "}
            {money(view.limits.cost_micros_limit)} (estimate)
          </p>
        )}
      </header>
      {workspaceActions?.length ? (
        <div
          role="group"
          aria-label="Workspace actions"
          className={styles.workspaceActions}
        >
          {workspaceActions.map(({ label, run }) => (
            <Button
              key={label}
              onClick={async () => {
                setWorkspaceProblem(null);
                try {
                  await run();
                } catch {
                  setWorkspaceProblem(`Could not open ${label.toLowerCase()}.`);
                }
              }}
            >
              {label}
            </Button>
          ))}
        </div>
      ) : null}
      {workspaceProblem && (
        <InlineNotice tone="danger">{workspaceProblem}</InlineNotice>
      )}
      {modeProblem && <InlineNotice tone="danger">{modeProblem}</InlineNotice>}
      {unreachable && (
        <InlineNotice tone="danger">{connection.problem}</InlineNotice>
      )}
      {connection.state === "reconnecting" && (
        <InlineNotice>
          Reconnecting… (last event {connection.lastSeq})
        </InlineNotice>
      )}
      {view && (
        <ApprovalQueue view={view} pending={selectPendingApprovals(view)} />
      )}
      <TaskListCard view={view} />
      <ol
        ref={logRef}
        className={styles.timeline}
        aria-label="Agent timeline"
        aria-live="off"
        tabIndex={0}
      >
        {view && view.timeline.length === 0 && (
          <li className={styles.empty}>
            Ask the agent to read, explain or change this codebase. It works in
            a sandbox copy, and every change and command waits for your
            approval.
          </li>
        )}
        {view?.timeline.map((item) => (
          <li
            key={`${item.kind}:${item.id}`}
            id={item.kind === "approval" ? `approval-${item.id}` : undefined}
          >
            {item.kind === "message" && view.messages[item.id] && (
              <MessageItem message={view.messages[item.id]!} view={view} />
            )}
            {item.kind === "workflow" && view.workflows[item.turn] && (
              <WorkflowCard workflow={view.workflows[item.turn]!} />
            )}
            {item.kind === "tool" && view.tools[item.id] && (
              <>
                <ToolCard tool={view.tools[item.id]!} />
                {view.tools[item.id]!.frameCount > 0 && (
                  <Filmstrip
                    count={view.tools[item.id]!.frameCount}
                    load={() => commands.loadFrames(sessionId, item.id)}
                  />
                )}
              </>
            )}
            {item.kind === "approval" && view.approvals[item.id] && (
              <ApprovalCard
                approval={view.approvals[item.id]!}
                view={view}
                commands={commands}
                sessionId={sessionId}
                onReview={onReview}
                planMode={planMode}
              />
            )}
            {item.kind === "diff" && view.diffs[item.id] && (
              <DiffCard
                diff={view.diffs[item.id]!}
                onReview={onReview}
                planMode={planMode}
              />
            )}
            {item.kind === "checkpoint" && view.checkpoints[item.id] && (
              <CheckpointCard
                checkpoint={view.checkpoints[item.id]!}
                view={view}
                sessionId={sessionId}
                commands={commands}
              />
            )}
            {item.kind === "test" && view.tests[item.id] && (
              <TestCard test={view.tests[item.id]!} />
            )}
            {item.kind === "plan" && view.plans[item.id] && (
              <PlanCard plan={view.plans[item.id]!} />
            )}
            {item.kind === "error" &&
              view.errors.find((e) => `error:${e.seq}` === item.id) && (
                <ErrorCard
                  error={view.errors.find((e) => `error:${e.seq}` === item.id)!}
                />
              )}
          </li>
        ))}
        {walkthroughFor(view) && (
          <li>
            <WalkthroughCard data={walkthroughFor(view)!} />
          </li>
        )}
      </ol>
      <Composer
        buildPreviewAvailable={buildPreviewAvailable}
        planMode={planMode}
        closedReason={closedReason}
        running={running}
        onSend={(text) => commands.sendMessage(sessionId, text)}
        onStop={() => void commands.interrupt(sessionId)}
      />
      <WorkspaceFilesDialog
        open={filesOpen}
        onClose={() => setFilesOpen(false)}
        sessionId={sessionId}
        view={view}
        commands={commands}
      />
    </section>
  );
}
