import { useState } from "react";
import { MarkdownView } from "../../../ui/MarkdownView";
import { Button } from "../../../ui/Button";
import { InlineNotice } from "../../../ui/InlineNotice";
import { StatusBadge } from "../../../ui/StatusBadge";
import type { AgentCommands } from "../commands";
import { describeProblem } from "../errors";
import type {
  AgentViewModel,
  ApprovalView,
  DiffView,
  ErrorView,
  MessageView,
  PlanView,
  TestView,
  ToolView,
} from "../state/viewModel";
import { countChanges } from "./hunks";
import styles from "./AgentPanel.module.css";

export function MessageItem({
  message,
  view,
}: {
  message: MessageView;
  view: AgentViewModel;
}) {
  if (message.role === "user")
    return (
      <article className={styles.user} aria-label="You said">
        <p>{message.text}</p>
      </article>
    );
  const claims = message.claimIds
    .map((id) => view.claims[id])
    .filter((c) => c !== undefined);
  return (
    <article className={styles.assistant} aria-label="Agent said">
      <MarkdownView text={message.text} />
      {!message.completed && (
        <p className={styles.muted}>
          <span aria-hidden="true">…</span> writing
        </p>
      )}
      {claims.length > 0 && (
        <ul className={styles.claims} aria-label="Evidence for this answer">
          {claims.map((claim) => (
            <li
              key={claim.claim_id}
              className={styles.claim}
              title={provenanceText(claim.provenance ?? [])}
            >
              <StatusBadge>{claim.kind}</StatusBadge>{" "}
              <StatusBadge
                tone={
                  claim.verifier === "verified"
                    ? "success"
                    : claim.verifier === "contradicted"
                      ? "danger"
                      : "warning"
                }
              >
                {claim.verifier ?? "unverified"}
              </StatusBadge>{" "}
              <span>{claim.text}</span>
            </li>
          ))}
        </ul>
      )}
    </article>
  );
}

function provenanceText(provenance: readonly object[]): string {
  return provenance
    .map((p) => {
      const v = p as Record<string, unknown>;
      if (typeof v.path === "string")
        return `${v.path}:${String(v.start_line)}-${String(v.end_line)}`;
      if (typeof v.tool_call_id === "string")
        return `result of ${v.tool_call_id}`;
      if (typeof v.statement_id === "string")
        return `report ${String(v.statement_id)}`;
      return "binary range";
    })
    .join("; ");
}

const TOOL_TONE: Record<string, "neutral" | "success" | "warning" | "danger"> =
  {
    ok: "success",
    partial: "warning",
    running: "neutral",
    proposed: "neutral",
    denied: "danger",
    invalid: "danger",
    timed_out: "danger",
    unavailable: "warning",
    outcome_unknown: "warning",
  };

const TOOL_WORDS: Record<string, string> = {
  proposed: "waiting",
  running: "running",
  ok: "done",
  partial: "partly done",
  denied: "denied",
  invalid: "invalid",
  timed_out: "timed out",
  unavailable: "unavailable",
  outcome_unknown: "outcome unknown",
};

export function ToolCard({ tool }: { tool: ToolView }) {
  const [open, setOpen] = useState(false);
  const output = tool.stdout + tool.stderr;
  return (
    <article className={styles.card} aria-label={`Tool call: ${tool.tool}`}>
      <div className={styles.cardHead}>
        <strong>{tool.tool}</strong>{" "}
        <StatusBadge tone={TOOL_TONE[tool.status] ?? "neutral"}>
          {TOOL_WORDS[tool.status] ?? tool.status}
        </StatusBadge>
      </div>
      {tool.argsPreview && (
        <code className={styles.args}>{tool.argsPreview}</code>
      )}
      {tool.summary && <p className={styles.muted}>{tool.summary}</p>}
      {output && (
        <>
          <button
            type="button"
            className={styles.link}
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            {open ? "Hide output" : "Show output"}
          </button>
          {open && <pre className={styles.output}>{output}</pre>}
        </>
      )}
    </article>
  );
}

export function ApprovalCard({
  approval,
  view,
  commands,
  sessionId,
  onReview,
  planMode = false,
}: {
  approval: ApprovalView;
  view: AgentViewModel;
  commands: AgentCommands;
  sessionId: string;
  onReview: (patchId: string) => void;
  planMode?: boolean;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const tool =
    approval.kind === "tool_call" ? view.tools[approval.ref] : undefined;
  const diff = approval.kind === "patch" ? view.diffs[approval.ref] : undefined;
  const rule = tool ? `${tool.tool} *` : undefined;

  async function answer(label: string, run: () => Promise<void>) {
    setBusy(label);
    setFailed(null);
    try {
      await run();
    } catch (error) {
      setFailed(describeProblem(error).message);
    } finally {
      setBusy(null);
    }
  }

  if (approval.status !== "pending") {
    const verdict =
      approval.status === "approved"
        ? approval.scope === "session_rule"
          ? `Allowed, and always allowed for ${approval.rule ?? "this kind of command"}`
          : "Allowed"
        : approval.status === "rejected"
          ? "Denied"
          : "Expired without an answer";
    return (
      <p className={styles.muted} role="note">
        {approval.kind === "patch" ? "Changes" : (tool?.tool ?? "Command")}:{" "}
        {verdict}.
      </p>
    );
  }
  if (approval.kind === "plan") {
    return (
      <section className={styles.approval} aria-label="Approval needed">
        <p className={styles.approvalTitle}>
          <strong>Approve this plan?</strong>
        </p>
        <p>The agent will follow the steps above once you approve.</p>
        <div className={styles.actions}>
          <Button
            intent="primary"
            pending={busy === "approve"}
            disabled={busy !== null}
            onClick={() =>
              answer("approve", () =>
                commands.answerApproval(sessionId, approval.id, {
                  decision: "approved",
                }),
              )
            }
          >
            Approve plan
          </Button>
          <Button
            intent="danger"
            pending={busy === "reject"}
            disabled={busy !== null}
            onClick={() =>
              answer("reject", () =>
                commands.answerApproval(sessionId, approval.id, {
                  decision: "rejected",
                }),
              )
            }
          >
            Reject plan
          </Button>
        </div>
        {failed && <InlineNotice tone="danger">{failed}</InlineNotice>}
      </section>
    );
  }
  if (planMode && approval.kind === "patch") {
    // Plan mode never offers to change files; a stray edit can only be turned down.
    return (
      <section className={styles.approval} aria-label="Approval needed">
        <p>Edits are not allowed in plan mode.</p>
        <div className={styles.actions}>
          <Button
            intent="danger"
            pending={busy === "reject"}
            disabled={busy !== null}
            onClick={() =>
              answer("reject", () =>
                commands.answerApproval(sessionId, approval.id, {
                  decision: "rejected",
                }),
              )
            }
          >
            Reject
          </Button>
        </div>
        {failed && <InlineNotice tone="danger">{failed}</InlineNotice>}
      </section>
    );
  }
  return (
    <section className={styles.approval} aria-label="Approval needed">
      <p className={styles.approvalTitle}>
        <strong>Approval needed</strong>{" "}
        {tool?.risk && (
          <StatusBadge tone="warning">{tool.risk} risk</StatusBadge>
        )}
      </p>
      {diff ? (
        <p>
          Review the changes to {diff.files.length}{" "}
          {diff.files.length === 1 ? "file" : "files"} before they are applied.
        </p>
      ) : (
        <p>
          Run <code>{tool?.argsPreview ?? approval.ref}</code>?
        </p>
      )}
      {approval.reason && <p className={styles.muted}>{approval.reason}</p>}
      <div className={styles.actions}>
        {diff ? (
          <>
            <Button intent="primary" onClick={() => onReview(diff.patchId)}>
              Review changes
            </Button>
            <Button
              pending={busy === "reject"}
              disabled={busy !== null}
              onClick={() =>
                answer("reject", () =>
                  commands.answerApproval(sessionId, approval.id, {
                    decision: "rejected",
                  }),
                )
              }
            >
              Reject all
            </Button>
          </>
        ) : (
          <>
            <Button
              intent="primary"
              pending={busy === "once"}
              disabled={busy !== null}
              onClick={() =>
                answer("once", () =>
                  commands.answerApproval(sessionId, approval.id, {
                    decision: "approved",
                    scope: "once",
                  }),
                )
              }
            >
              Allow once
            </Button>
            <Button
              pending={busy === "always"}
              disabled={busy !== null}
              title={rule ? `Always allow ${rule} in this session` : undefined}
              onClick={() =>
                answer("always", () =>
                  commands.answerApproval(sessionId, approval.id, {
                    decision: "approved",
                    scope: "session_rule",
                    rule,
                  }),
                )
              }
            >
              Always allow
            </Button>
            <Button
              intent="danger"
              pending={busy === "deny"}
              disabled={busy !== null}
              onClick={() =>
                answer("deny", () =>
                  commands.answerApproval(sessionId, approval.id, {
                    decision: "rejected",
                  }),
                )
              }
            >
              Deny
            </Button>
          </>
        )}
      </div>
      {rule && (
        <p className={styles.muted}>
          Always allow applies the rule <code>{rule}</code> for this session.
        </p>
      )}
      {failed && <InlineNotice tone="danger">{failed}</InlineNotice>}
    </section>
  );
}

export function DiffCard({
  diff,
  onReview,
  planMode = false,
}: {
  diff: DiffView;
  onReview: (patchId: string) => void;
  planMode?: boolean;
}) {
  const { hunks, added, removed } = countChanges(diff.files);
  const result =
    diff.decision === "applied"
      ? "applied"
      : diff.decision === "partially_applied"
        ? `${diff.hunksApplied.length} of ${hunks} hunks applied`
        : diff.decision === "rejected"
          ? "rejected"
          : "waiting for review";
  return (
    <article className={styles.card} aria-label="Proposed changes">
      <div className={styles.cardHead}>
        <strong>Proposed changes</strong>{" "}
        <StatusBadge
          tone={
            diff.decision
              ? diff.decision === "rejected"
                ? "danger"
                : "success"
              : "warning"
          }
        >
          {result}
        </StatusBadge>
      </div>
      <p>
        {diff.files.length} {diff.files.length === 1 ? "file" : "files"} ·{" "}
        {hunks} {hunks === 1 ? "hunk" : "hunks"} · +{added} −{removed}
      </p>
      <ul className={styles.paths}>
        {diff.files.map((f) => (
          <li key={f.path}>
            <code>{f.path}</code>
          </li>
        ))}
      </ul>
      {!diff.decision && !planMode && (
        <Button onClick={() => onReview(diff.patchId)}>Review changes</Button>
      )}
    </article>
  );
}

export function TestCard({ test }: { test: TestView }) {
  return (
    <article className={styles.card} aria-label="Test result">
      <div className={styles.cardHead}>
        <strong>{test.runner}</strong>{" "}
        <StatusBadge tone={test.failed > 0 ? "danger" : "success"}>
          {test.failed > 0 ? "failing" : "passing"}
        </StatusBadge>
      </div>
      <p>
        {test.passed} passed, {test.failed} failed, {test.skipped} skipped
      </p>
      {test.failures.length > 0 && (
        <ul className={styles.paths} aria-label="Failing tests">
          {test.failures.map((f) => (
            <li key={`${f.file}:${f.line}:${f.name}`}>
              <code>{f.name}</code>
              {f.file && (
                <span className={styles.muted}>
                  {" "}
                  {f.file}
                  {f.line ? `:${f.line}` : ""}
                </span>
              )}
              {f.message && <div className={styles.muted}>{f.message}</div>}
            </li>
          ))}
        </ul>
      )}
    </article>
  );
}

export function PlanCard({ plan }: { plan: PlanView }) {
  return (
    <article className={styles.card} aria-label="Plan">
      <strong>Plan</strong>
      <ol className={styles.paths}>
        {plan.steps.map((step) => (
          <li key={step.id}>
            {step.title}{" "}
            <span className={styles.muted}>
              ({(step.status ?? "pending").replace("_", " ")})
            </span>
          </li>
        ))}
      </ol>
    </article>
  );
}

export function ErrorCard({ error }: { error: ErrorView }) {
  return (
    <InlineNotice tone="danger">
      {error.message}{" "}
      <span className={styles.muted}>
        ({error.code}
        {error.retryable ? ", you can try again" : ""})
      </span>
    </InlineNotice>
  );
}
