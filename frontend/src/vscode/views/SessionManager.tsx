import { useState } from "react";
import styles from "./SessionManager.module.css";
import { groupRows, type SessionRow } from "./sessionRows";

export type Answer = "approved" | "rejected";

interface Props {
  rows: readonly SessionRow[];
  /** The session this workbench is on, if any. */
  current: string | null;
  onOpen: (row: SessionRow) => void;
  /** Answers one request once; rejects when it could not be sent. */
  onAnswer: (row: SessionRow, answer: Answer) => Promise<void>;
  /** Starts a new session where one can be started from here. */
  onNew?: () => void;
}

const BADGE_COLOUR: Record<SessionRow["badge"], string> = {
  "needs approval": "var(--cs-warning)",
  running: "var(--cs-action)",
  idle: "var(--cs-muted)",
  stopped: "var(--cs-muted)",
  failed: "var(--cs-danger)",
};

/** Every session in sections by what it needs from the person; low-risk requests can be answered in place. */
export function SessionManager({
  rows,
  current,
  onOpen,
  onAnswer,
  onNew,
}: Props) {
  const groups = groupRows(rows);
  const needing = rows.filter((row) => row.group === "needs you").length;
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  async function answer(row: SessionRow, decision: Answer) {
    setBusy(row.id);
    setProblem(null);
    try {
      await onAnswer(row, decision);
    } catch {
      setProblem("The answer could not be sent. Open the session to decide.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className={styles.root}>
      <div className={styles.top}>
        <span role="status" className={styles.status}>
          {needing === 0
            ? "Nothing needs you."
            : needing === 1
              ? "1 session needs you."
              : `${needing} sessions need you.`}
        </span>
        {onNew && (
          <button type="button" className={styles.new} onClick={onNew}>
            New session
          </button>
        )}
      </div>
      {problem && (
        <p role="alert" className={styles.problem}>
          {problem}
        </p>
      )}
      {groups.map((group) => (
        <section
          key={group.key}
          aria-label={group.key}
          className={styles.group}
        >
          <h3>
            {group.key} ({group.rows.length})
          </h3>
          <ul role="list" className={styles.list}>
            {group.rows.map((row) => (
              <li key={row.id}>
                <button
                  type="button"
                  className={styles.row}
                  disabled={!row.target}
                  aria-current={row.id === current ? "true" : undefined}
                  onClick={() => onOpen(row)}
                >
                  <span className={styles.line}>
                    <span className={styles.title}>{row.title}</span>
                    <span
                      className={styles.badge}
                      style={{ color: BADGE_COLOUR[row.badge] }}
                    >
                      {row.badge}
                    </span>
                  </span>
                  {row.lastMessage && (
                    <span className={styles.last}>{row.lastMessage}</span>
                  )}
                  <span className={styles.detail}>{row.detail}</span>
                </button>
                {row.waiting && (
                  <div
                    role="group"
                    aria-label={`${row.waiting.title} in ${row.title}`}
                    className={styles.waiting}
                  >
                    <strong>{row.waiting.title}</strong>
                    {row.waiting.steps ? (
                      <ol>
                        {row.waiting.steps.map((step, index) => (
                          <li key={index}>{step}</li>
                        ))}
                      </ol>
                    ) : (
                      row.waiting.detail && (
                        <code>{row.waiting.detail.slice(0, 300)}</code>
                      )
                    )}
                    <div className={styles.actions}>
                      {row.waiting.inline ? (
                        <>
                          <button
                            type="button"
                            disabled={busy !== null}
                            onClick={() => void answer(row, "approved")}
                          >
                            Allow once
                          </button>
                          <button
                            type="button"
                            disabled={busy !== null}
                            onClick={() => void answer(row, "rejected")}
                          >
                            Deny
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          disabled={!row.target}
                          onClick={() => onOpen(row)}
                        >
                          Open to review
                        </button>
                      )}
                    </div>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
