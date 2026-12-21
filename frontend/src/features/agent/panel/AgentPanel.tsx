import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { describeProblem } from "../errors";
import {
  changedPaths,
  WorkspaceFilesDialog,
} from "../files/WorkspaceFilesDialog";
import { selectPendingApprovals } from "../state/selectors";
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
import { taskList } from "./artifacts";
import {
  ArrowDownIcon,
  BackIcon,
  FilesIcon,
  MarkIcon,
  MoreIcon,
} from "./icons";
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
  /** Shown in the message box's toolbar (the Agent drives switch). */
  composerLead?: ReactNode;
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
  composerLead,
  workspaceActions,
}: Props) {
  const logRef = useRef<HTMLOListElement>(null);
  const items = view?.timeline.length ?? 0;
  const lastText = view ? Object.values(view.messages).at(-1)?.text.length : 0;
  // New content follows the bottom only while the reader is at the bottom: scrolling up to read
  // stays put, and a button brings them back.
  const [atBottom, setAtBottom] = useState(true);
  const [menuOpen, setMenuOpen] = useState(false);
  useEffect(() => {
    const el = logRef.current;
    if (el && atBottom) el.scrollTop = el.scrollHeight;
  }, [items, lastText, atBottom]);
  function onScroll() {
    const el = logRef.current;
    if (el) setAtBottom(el.scrollHeight - el.scrollTop - el.clientHeight < 48);
  }
  function jumpToLatest() {
    const el = logRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
    setAtBottom(true);
  }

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
        {onBack && (
          <button
            type="button"
            className={styles.iconButton}
            onClick={onBack}
            aria-label="Back to sessions"
            title="Sessions"
          >
            <BackIcon />
          </button>
        )}
        <h2 className={styles.srOnly}>Agent</h2>
        <p role="status" className={styles.status} data-state={status}>
          <span className={styles.dot} aria-hidden="true" />
          {agentStatusLabel(view)}
        </p>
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
        <button
          type="button"
          className={styles.iconButton}
          onClick={() => setFilesOpen(true)}
          aria-label="Workspace files"
          title={
            fileCount > 0 ? `Workspace files (${fileCount})` : "Workspace files"
          }
        >
          <FilesIcon />
          {fileCount > 0 && <span className={styles.count}>{fileCount}</span>}
        </button>
        <div className={styles.menuWrap}>
          <button
            type="button"
            className={styles.iconButton}
            aria-label="More actions"
            aria-haspopup="true"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((open) => !open)}
          >
            <MoreIcon />
          </button>
          {menuOpen && (
            <div
              className={styles.menu}
              onKeyDown={(event) => {
                if (event.key === "Escape") {
                  event.stopPropagation();
                  setMenuOpen(false);
                }
              }}
            >
              {workspaceActions?.length ? (
                <div
                  role="group"
                  aria-label="Workspace actions"
                  className={styles.menuList}
                >
                  {workspaceActions.map(({ label, run }) => (
                    <button
                      key={label}
                      type="button"
                      className={styles.menuItem}
                      onClick={async () => {
                        setWorkspaceProblem(null);
                        setMenuOpen(false);
                        try {
                          await run();
                        } catch {
                          setWorkspaceProblem(
                            `Could not open ${label.toLowerCase()}.`,
                          );
                        }
                      }}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              ) : null}
            </div>
          )}
        </div>
      </header>
      {view?.limits && (
        <p className={styles.budget}>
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
      <div className={styles.body}>
        <ol
          ref={logRef}
          className={styles.timeline}
          aria-label="Agent timeline"
          aria-live="off"
          tabIndex={0}
          onScroll={onScroll}
        >
          {taskList(view) && (
            <li>
              <TaskListCard view={view} />
            </li>
          )}
          {view && view.timeline.length === 0 && (
            <li className={styles.empty}>
              <span className={styles.mark}>
                <MarkIcon />
              </span>
              <strong className={styles.greeting}>What should we build?</strong>
              <span className={styles.emptyHint}>
                Describe it in plain words. The agent works in a sandbox copy of
                your project, and every change and command waits for your
                approval unless Agent drives is on.
              </span>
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
                  askedBelow={selectPendingApprovals(view).some(
                    (approval) =>
                      approval.kind === "patch" && approval.ref === item.id,
                  )}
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
                    error={view.errors.find(
                      (e) => `error:${e.seq}` === item.id,
                    )!}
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
        {!atBottom && (
          <button type="button" className={styles.jump} onClick={jumpToLatest}>
            <ArrowDownIcon /> Jump to latest
          </button>
        )}
      </div>
      {view && (
        <div className={styles.dock}>
          <ApprovalQueue view={view} pending={selectPendingApprovals(view)} />
        </div>
      )}
      <Composer
        lead={composerLead}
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
