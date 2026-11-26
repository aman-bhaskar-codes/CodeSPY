import { useEffect, useRef, type KeyboardEvent } from "react";
import { InlineNotice } from "../../../ui/InlineNotice";
import { StatusBadge } from "../../../ui/StatusBadge";
import type { AgentCommands } from "../commands";
import type { ConnectionStatus } from "../state/sessionConnection";
import type { AgentViewModel } from "../state/viewModel";
import {
  ApprovalCard,
  DiffCard,
  ErrorCard,
  MessageItem,
  PlanCard,
  TestCard,
  ToolCard,
} from "./cards";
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
}

/** The agent beside the code: the conversation as a timeline of messages and cards, and the message box. */
export function AgentPanel({
  sessionId,
  view,
  connection,
  commands,
  onReview,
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
        <StatusBadge
          tone={
            running
              ? "success"
              : status === "waiting_approval"
                ? "warning"
                : "neutral"
          }
        >
          {view?.mode === "plan" ? "Plan mode" : "Act mode"}
        </StatusBadge>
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
            {money(view.limits.cost_micros_limit)}
          </p>
        )}
      </header>
      {unreachable && (
        <InlineNotice tone="danger">{connection.problem}</InlineNotice>
      )}
      {connection.state === "reconnecting" && (
        <InlineNotice>
          Reconnecting… (last event {connection.lastSeq})
        </InlineNotice>
      )}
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
          <li key={`${item.kind}:${item.id}`}>
            {item.kind === "message" && view.messages[item.id] && (
              <MessageItem message={view.messages[item.id]!} view={view} />
            )}
            {item.kind === "tool" && view.tools[item.id] && (
              <ToolCard tool={view.tools[item.id]!} />
            )}
            {item.kind === "approval" && view.approvals[item.id] && (
              <ApprovalCard
                approval={view.approvals[item.id]!}
                view={view}
                commands={commands}
                sessionId={sessionId}
                onReview={onReview}
              />
            )}
            {item.kind === "diff" && view.diffs[item.id] && (
              <DiffCard diff={view.diffs[item.id]!} onReview={onReview} />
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
      </ol>
      <Composer
        closedReason={closedReason}
        running={running}
        onSend={(text) => commands.sendMessage(sessionId, text)}
        onStop={() => void commands.interrupt(sessionId)}
      />
    </section>
  );
}
