import { ruleLabel, summariseBrowserCheck } from "./describe";
import { useState } from "react";
import { MarkdownView } from "../../../ui/MarkdownView";
import { Button } from "../../../ui/Button";
import { InlineNotice } from "../../../ui/InlineNotice";
import { StatusBadge } from "../../../ui/StatusBadge";
import type { AgentCommands } from "../commands";
import { describeProblem } from "../errors";
import type { OfferedTool, WorkflowRouted } from "../protocol";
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
import { ClaimChip } from "./ClaimChip";
import { countChanges } from "./hunks";
import { useOpenSource } from "./openSource";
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
        <UserText text={message.text} />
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
            <ClaimChip key={claim.claim_id} claim={claim} />
          ))}
        </ul>
      )}
    </article>
  );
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

const WORKFLOW_NAMES: Record<WorkflowRouted["workflow"], string> = {
  evidence_lookup: "Evidence lookup",
  reverse_engineer: "Reverse engineer",
  improve: "Improve",
  preview_check: "Preview check",
  clarify: "Clarify",
};

const TOOL_SOURCES: Record<OfferedTool["source"], string> = {
  builtin: "Built-in",
  codespy_mcp: "CodeSPY MCP",
  workspace_preview: "Workspace preview",
};

const SKILL_LABELS: Record<string, string> = {
  "trace-feature": "Trace a feature",
  "build-starter": "Build a starter",
  "fix-failing-test": "Fix a failing test",
  "verify-ui": "Verify the UI",
};

export function WorkflowCard({ workflow }: { workflow: WorkflowRouted }) {
  const [open, setOpen] = useState(false);
  return (
    <section className={styles.card} aria-label="Workflow">
      <strong>{WORKFLOW_NAMES[workflow.workflow]}</strong>
      {workflow.skill && (
        <p className={styles.muted}>
          Skill · {SKILL_LABELS[workflow.skill] ?? workflow.skill}
        </p>
      )}
      {workflow.tools.length > 0 ? (
        <div>
          <button
            type="button"
            className={styles.link}
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            Offered tools ({workflow.tools.length})
          </button>
          {open &&
            Object.entries(TOOL_SOURCES).map(([source, label]) => {
              const tools = workflow.tools.filter(
                (tool) => tool.source === source,
              );
              return tools.length > 0 ? (
                <div key={source}>
                  <strong>{label}</strong>
                  <ul>
                    {tools.map((tool) => (
                      <li key={tool.id}>
                        <code>{tool.id}</code>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null;
            })}
        </div>
      ) : (
        <p className={styles.muted}>
          {workflow.workflow === "preview_check"
            ? "Preview unavailable for this turn."
            : "No tools offered."}
        </p>
      )}
    </section>
  );
}

export function ToolCard({ tool }: { tool: ToolView }) {
  const tone = TOOL_TONE[tool.status] ?? "neutral";
  // A failed call opens by itself: that is the row a reader needs to see.
  const [open, setOpen] = useState(tone === "danger");
  const [showOutput, setShowOutput] = useState(false);
  const output = tool.stdout + tool.stderr;
  const openSource = useOpenSource();
  const oneLine = tool.summary ?? tool.argsPreview ?? "";
  return (
    <article
      className={styles.step}
      aria-label={`Tool call: ${tool.tool}`}
      data-open={open}
      data-tone={tone}
    >
      <button
        type="button"
        className={styles.stepRow}
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <span className={styles.stepDot} aria-hidden="true" />
        <strong className={styles.stepName}>{tool.tool}</strong>
        <span className={styles.stepSummary}>{oneLine}</span>
        <StatusBadge tone={tone}>
          {TOOL_WORDS[tool.status] ?? tool.status}
        </StatusBadge>
      </button>
      <div className={styles.detail}>
        {tool.source && (
          <p className={styles.muted}>{TOOL_SOURCES[tool.source]}</p>
        )}
        {tool.argsPreview &&
          (summariseBrowserCheck(tool.argsPreview) ? (
            <ol className={styles.steps} aria-label="Browser check steps">
              {summariseBrowserCheck(tool.argsPreview)!.steps.map(
                (line, index) => (
                  <li key={index}>{line}</li>
                ),
              )}
            </ol>
          ) : (
            <code className={styles.args}>{tool.argsPreview}</code>
          ))}
        {tool.summary && <p className={styles.muted}>{tool.summary}</p>}
        {tool.evidence.some(
          ({ provenance }) => provenance?.kind === "source_range",
        ) && (
          <ul className={styles.claims} aria-label="Tool sources">
            {tool.evidence.map(({ evidence_id, provenance }) => {
              if (provenance?.kind !== "source_range") return null;
              const { path, start_line } = provenance;
              const label = `${path}:${start_line}`;
              return (
                <li key={evidence_id}>
                  {openSource ? (
                    <button
                      type="button"
                      className={styles.claimSource}
                      aria-label={`Open ${label}`}
                      onClick={() => openSource(path, start_line)}
                    >
                      {label}
                    </button>
                  ) : (
                    <code>{label}</code>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        {output && (
          <>
            <button
              type="button"
              className={styles.link}
              aria-expanded={showOutput}
              onClick={() => setShowOutput(!showOutput)}
            >
              {showOutput ? "Hide output" : "Show output"}
            </button>
            {showOutput && <pre className={styles.output}>{output}</pre>}
          </>
        )}
      </div>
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
  const [comments, setComments] = useState<Record<string, string>>({});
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
      <p className={styles.verdict} role="note">
        {approval.kind === "patch" ? "Changes" : (tool?.tool ?? "Command")}:{" "}
        {verdict}.
      </p>
    );
  }
  if (approval.kind === "plan") {
    const plan = view.plans[approval.ref];
    const written = (plan?.steps ?? []).flatMap((step, index) => {
      const text = (comments[step.id] ?? "").trim();
      return text ? [`Step ${index + 1} (${step.title}): ${text}`] : [];
    });
    return (
      <section className={styles.approval} aria-label="Approval needed">
        <p className={styles.approvalTitle}>
          <strong>Approve this plan?</strong>
        </p>
        <p>The agent will follow the steps above once you approve.</p>
        {plan && plan.steps.length > 0 && (
          <ol className={styles.steps} aria-label="Comment on plan steps">
            {plan.steps.map((step, index) => (
              <li key={step.id}>
                {step.title}
                <input
                  type="text"
                  className={styles.stepComment}
                  aria-label={`Comment on step ${index + 1}: ${step.title}`}
                  placeholder="Add a comment (optional)"
                  maxLength={400}
                  value={comments[step.id] ?? ""}
                  onChange={(event) =>
                    setComments((all) => ({
                      ...all,
                      [step.id]: event.target.value,
                    }))
                  }
                />
              </li>
            ))}
          </ol>
        )}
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
              answer("reject", async () => {
                await commands.answerApproval(sessionId, approval.id, {
                  decision: "rejected",
                });
                if (written.length > 0)
                  await commands.sendMessage(
                    sessionId,
                    `Please revise the plan:\n${written.join("\n")}`,
                  );
              })
            }
          >
            {written.length > 0 ? "Reject and send comments" : "Reject plan"}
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
        <ApprovalWhat preview={tool?.argsPreview} fallback={approval.ref} />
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
              title={
                rule
                  ? `Always allow ${ruleLabel(rule)} in this session (rule: ${rule})`
                  : undefined
              }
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
          Always allow stops asking about <strong>{ruleLabel(rule)}</strong> for
          the rest of this session.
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
  askedBelow = false,
}: {
  diff: DiffView;
  onReview: (patchId: string) => void;
  planMode?: boolean;
  /** An approval card already offers the review, so this card does not repeat the button. */
  askedBelow?: boolean;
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
      {!diff.decision && !planMode && !askedBelow && (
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

/** What kind of trouble an error code is, in words, and what the person can do about it. */
export function errorKind(error: ErrorView): { title: string; next: string } {
  if (error.code === "model_quota_exhausted")
    return {
      title: "Model quota used up",
      next: "Waiting will not help. Try after the quota resets, or use another key or model.",
    };
  if (error.code === "model_authentication")
    return {
      title: "Model key refused",
      next: "The owner needs to check the model key.",
    };
  if (error.code.startsWith("model_"))
    return {
      title: "Model unavailable",
      next: error.retryable
        ? "Send your message again in a moment."
        : "Start a new session or rephrase.",
    };
  if (error.code.startsWith("tool_") || error.code.includes("unavailable"))
    return {
      title: "Tool unavailable",
      next: "The agent continues without it, or ask again later.",
    };
  if (error.code === "outcome_unknown" || error.code.includes("unknown"))
    return {
      title: "Outcome unknown",
      next: "Check the files and the terminal before trusting the last step.",
    };
  if (error.code.endsWith("_ceiling") || error.code === "unverified_result")
    return {
      title: "Stopped before finishing",
      next: "Read what was done, then continue or take over.",
    };
  return {
    title: "Something went wrong",
    next: error.retryable ? "You can try again." : "Start a new turn.",
  };
}

export function ErrorCard({ error }: { error: ErrorView }) {
  const kind = errorKind(error);
  return (
    <div className={styles.error} role="alert">
      <strong>{kind.title}.</strong>
      <p>{error.message}</p>
      <p className={styles.muted}>{kind.next}</p>
      <code className={styles.errorCode}>{error.code}</code>
    </div>
  );
}

function approvalLabel(approval: ApprovalView, view: AgentViewModel): string {
  if (approval.kind === "patch") {
    const files = view.diffs[approval.ref]?.files.length ?? 0;
    return `Review changes to ${files} ${files === 1 ? "file" : "files"}`;
  }
  if (approval.kind === "plan") return "Approve the plan";
  if (approval.kind === "publish") return "Approve publishing";
  const tool = view.tools[approval.ref];
  return tool ? `Allow ${tool.tool}` : "Allow a command";
}

/** The answers the agent is waiting for, in one place with a jump to each. */
const LONG_MESSAGE = 320;

/** A long request shows its first lines with a control to read the rest, so it does not push the work out of view. */
function UserText({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  if (text.length <= LONG_MESSAGE) return <p>{text}</p>;
  return (
    <>
      <p>{open ? text : `${text.slice(0, LONG_MESSAGE).trimEnd()}…`}</p>
      <button
        type="button"
        className={styles.linkButton}
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        {open ? "Show less" : "Show more"}
      </button>
    </>
  );
}

function ApprovalWhat({
  preview,
  fallback,
}: {
  preview: string | undefined;
  fallback: string;
}) {
  const summary = summariseBrowserCheck(preview);
  if (!summary)
    return (
      <p>
        Run <code>{preview ?? fallback}</code>?
      </p>
    );
  return (
    <div>
      <p>{summary.title}?</p>
      <ol>
        {summary.steps.map((line, index) => (
          <li key={index}>{line}</li>
        ))}
      </ol>
    </div>
  );
}

export function ApprovalQueue({
  view,
  pending,
}: {
  view: AgentViewModel;
  pending: ApprovalView[];
}) {
  if (pending.length === 0) return null;
  return (
    <nav className={styles.queue} aria-label="Waiting for you">
      <strong>
        {pending.length === 1
          ? "1 answer needed"
          : `${pending.length} answers needed`}
      </strong>
      <ul>
        {pending.map((approval) => (
          <li key={approval.id}>
            <a
              href={`#approval-${approval.id}`}
              onClick={(event) => {
                event.preventDefault();
                document
                  .getElementById(`approval-${approval.id}`)
                  ?.scrollIntoView?.({ block: "center" });
              }}
            >
              {approvalLabel(approval, view)}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}
