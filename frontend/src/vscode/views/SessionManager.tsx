import { useState, type CSSProperties } from "react";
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

const flat: CSSProperties = {
  border: 0,
  color: "inherit",
  font: "inherit",
  background: "transparent",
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
    <div>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          padding: "6px 12px",
        }}
      >
        <span role="status" style={{ color: "var(--cs-muted)" }}>
          {needing === 0
            ? "Nothing needs you."
            : needing === 1
              ? "1 session needs you."
              : `${needing} sessions need you.`}
        </span>
        {onNew && (
          <button
            type="button"
            onClick={onNew}
            style={{
              ...flat,
              cursor: "pointer",
              color: "var(--cs-action)",
              textDecoration: "underline",
            }}
          >
            New session
          </button>
        )}
      </div>
      {problem && (
        <p
          role="alert"
          style={{ padding: "0 12px", color: "var(--cs-danger)" }}
        >
          {problem}
        </p>
      )}
      {groups.map((group) => (
        <section key={group.key} aria-label={group.key}>
          <h3
            style={{
              margin: 0,
              padding: "6px 12px 2px",
              fontSize: "inherit",
              textTransform: "uppercase",
              letterSpacing: 0.4,
              color: "var(--cs-muted)",
            }}
          >
            {group.key} ({group.rows.length})
          </h3>
          <ul role="list" style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {group.rows.map((row) => (
              <li key={row.id}>
                <button
                  type="button"
                  disabled={!row.target}
                  aria-current={row.id === current ? "true" : undefined}
                  onClick={() => onOpen(row)}
                  style={{
                    ...flat,
                    display: "block",
                    width: "100%",
                    textAlign: "left",
                    padding: "6px 12px",
                    cursor: row.target ? "pointer" : "default",
                    background:
                      row.id === current
                        ? "var(--vscode-list-inactiveSelectionBackground, transparent)"
                        : "transparent",
                  }}
                >
                  <span
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      gap: 8,
                    }}
                  >
                    <span
                      style={{
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                      }}
                    >
                      {row.title}
                    </span>
                    <span
                      style={{
                        color: BADGE_COLOUR[row.badge],
                        whiteSpace: "nowrap",
                      }}
                    >
                      {row.badge}
                    </span>
                  </span>
                  {row.lastMessage && (
                    <span
                      style={{
                        display: "block",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                      }}
                    >
                      {row.lastMessage}
                    </span>
                  )}
                  <span style={{ color: "var(--cs-muted)" }}>{row.detail}</span>
                </button>
                {row.waiting && (
                  <div
                    role="group"
                    aria-label={`${row.waiting.title} in ${row.title}`}
                    style={{
                      margin: "0 12px 6px",
                      padding: "6px 8px",
                      borderLeft: "3px solid var(--cs-warning)",
                    }}
                  >
                    <strong>{row.waiting.title}</strong>
                    {row.waiting.steps ? (
                      <ol style={{ margin: "2px 0", paddingLeft: 20 }}>
                        {row.waiting.steps.map((step, index) => (
                          <li key={index}>{step}</li>
                        ))}
                      </ol>
                    ) : (
                      row.waiting.detail && (
                        <code
                          style={{
                            display: "block",
                            margin: "2px 0",
                            overflowWrap: "anywhere",
                          }}
                        >
                          {row.waiting.detail.slice(0, 300)}
                        </code>
                      )
                    )}
                    <div style={{ display: "flex", gap: 8, marginTop: 4 }}>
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
