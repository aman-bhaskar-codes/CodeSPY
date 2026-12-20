import { useState } from "react";
import {
  taskList,
  walkthrough,
  type TaskState,
  type Walkthrough,
} from "./artifacts";
import type { AgentViewModel } from "../state/viewModel";
import styles from "./AgentPanel.module.css";

const MARK: Record<TaskState, { sign: string; word: string }> = {
  todo: { sign: "○", word: "to do" },
  doing: { sign: "◐", word: "in progress" },
  done: { sign: "●", word: "done" },
  failed: { sign: "✕", word: "failed" },
  skipped: { sign: "–", word: "skipped" },
};

/** What the agent is working through, kept above the conversation so progress is visible without scrolling. */
export function TaskListCard({ view }: { view: AgentViewModel | undefined }) {
  const [open, setOpen] = useState(true);
  const list = taskList(view);
  if (!list) return null;
  const done = list.items.filter(
    (i) => i.state === "done" || i.state === "skipped",
  ).length;
  return (
    <section className={styles.artifact} aria-label="Task list">
      <button
        type="button"
        className={styles.artifactHead}
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <strong>Task list</strong>
        <span className={styles.muted}>
          {done} of {list.items.length} done
        </span>
      </button>
      {open && (
        <ul className={styles.tasks}>
          {list.items.map((item) => (
            <li key={item.id} data-state={item.state}>
              <span aria-hidden="true">{MARK[item.state].sign}</span>{" "}
              {item.title}
              <span className={styles.srOnly}> ({MARK[item.state].word})</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** The short account of a finished turn: what changed, what was proved, and what still looks wrong. */
export function WalkthroughCard({ data }: { data: Walkthrough }) {
  return (
    <article className={styles.artifact} aria-label="Walkthrough">
      <strong>Walkthrough</strong>
      <dl className={styles.facts}>
        {data.files.length > 0 && (
          <>
            <dt>Changed</dt>
            <dd>
              {plural(data.files.length, "file", "files")}:{" "}
              {data.files.map((f) => f.path).join(", ")}
            </dd>
          </>
        )}
        {data.tests.length > 0 && (
          <>
            <dt>Tests</dt>
            <dd>
              {data.tests
                .map(
                  (t) =>
                    `${t.runner}: ${t.passed} passed, ${t.failed} failed${t.skipped ? `, ${t.skipped} skipped` : ""}`,
                )
                .join("; ")}
            </dd>
          </>
        )}
        {data.checks.length > 0 && (
          <>
            <dt>Browser checks</dt>
            <dd>
              {plural(data.checks.length, "check", "checks")},{" "}
              {data.checks.filter((c) => c.ok).length} passed
            </dd>
          </>
        )}
        {data.approvalsAsked > 0 && (
          <>
            <dt>Asked you</dt>
            <dd>{plural(data.approvalsAsked, "time", "times")}</dd>
          </>
        )}
      </dl>
      {data.problems.length > 0 ? (
        <>
          <p className={styles.problemsHead}>Still open</p>
          <ul>
            {data.problems.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </>
      ) : (
        <p className={styles.muted}>
          Nothing left open that the agent knows of.
        </p>
      )}
    </article>
  );
}

/** The walkthrough for the latest turn, once the agent has stopped working. */
export function walkthroughFor(
  view: AgentViewModel | undefined,
): Walkthrough | null {
  if (!view) return null;
  if (view.status === "running" || view.status === "waiting_approval")
    return null;
  return walkthrough(view, view.turn);
}
