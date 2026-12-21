import { useEffect, useState } from "react";
import styles from "./AgentDrivesControl.module.css";
import {
  readTakeOver,
  type AgentCommands,
} from "../../features/agent/commands";

interface Props {
  sessionId: string;
  commands: Pick<AgentCommands, "setTakeOver" | "interrupt">;
  /** The server's value for this session, read once; tests pass a fake. */
  read?: (sessionId: string) => Promise<boolean>;
  onChange: (enabled: boolean) => void;
  /** In the message box's toolbar: a small switch, with the driving notice and Stop beside it. */
  compact?: boolean;
}

/**
 * The one switch for "Agent drives". On: the editor follows the agent and plain test and build
 * commands and edits run without asking (anything else still asks). Stop interrupts the turn and
 * turns the switch off, so one click gets control back.
 */
export function AgentDrivesControl({
  sessionId,
  commands,
  read = readTakeOver,
  onChange,
  compact = false,
}: Props) {
  const [enabled, setEnabled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    read(sessionId)
      .then((value) => {
        if (!live) return;
        setEnabled(value);
        onChange(value);
      })
      .catch(() => undefined); // unknown means off
    return () => {
      live = false;
    };
  }, [sessionId, read, onChange]);

  const apply = async (next: boolean) => {
    setBusy(true);
    setProblem(null);
    try {
      await commands.setTakeOver(sessionId, next);
      setEnabled(next);
      onChange(next);
    } catch {
      setProblem(
        next
          ? "Agent drives could not be turned on. It can only change between turns."
          : "Agent drives could not be turned off. Try Stop.",
      );
    } finally {
      setBusy(false);
    }
  };

  const stop = async () => {
    setBusy(true);
    setProblem(null);
    try {
      await commands.interrupt(sessionId);
    } catch {
      setProblem("Stop did not go through. Try again.");
    }
    // The switch can change only between turns, and the turn takes a moment to end after a stop:
    // try again briefly, and say so if it will not go off.
    let off = false;
    for (let attempt = 0; attempt < 8 && !off; attempt++) {
      try {
        await commands.setTakeOver(sessionId, false);
        off = true;
      } catch {
        await new Promise((resolve) => setTimeout(resolve, 400));
      }
    }
    if (off) {
      setEnabled(false);
      onChange(false);
    } else {
      setProblem("Stopped, but Agent drives is still on. Turn it off below.");
    }
    setBusy(false);
  };

  if (compact)
    return (
      <div
        role="group"
        aria-label="Agent drives"
        className={styles.compact}
        data-enabled={enabled}
      >
        <label className={styles.pill} data-on={enabled}>
          <input
            type="checkbox"
            role="switch"
            checked={enabled}
            disabled={busy}
            onChange={(event) => void apply(event.target.checked)}
          />
          Agent drives
        </label>
        {enabled ? (
          <>
            <span role="status" className={styles.note}>
              Tests, builds and edits run without asking.
            </span>
            <button
              type="button"
              className={styles.stop}
              disabled={busy}
              onClick={() => void stop()}
            >
              Stop
            </button>
          </>
        ) : null}
        {problem ? (
          <span role="alert" className={styles.problem}>
            {problem}
          </span>
        ) : null}
      </div>
    );

  return (
    <div
      role="group"
      aria-label="Agent drives"
      style={{
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        gap: 8,
        padding: "6px 12px",
        borderBottom: "1px solid var(--vscode-panel-border, #444)",
        borderLeft: enabled
          ? "4px solid var(--cs-warning, #d29922)"
          : "4px solid transparent",
      }}
    >
      <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
        <input
          type="checkbox"
          role="switch"
          checked={enabled}
          disabled={busy}
          onChange={(event) => void apply(event.target.checked)}
        />
        Agent drives
      </label>
      {enabled ? (
        <>
          <span role="status">
            The agent is driving. Tests, builds and edits run without asking.
          </span>
          <button type="button" disabled={busy} onClick={() => void stop()}>
            Stop
          </button>
        </>
      ) : null}
      {problem ? <span role="alert">{problem}</span> : null}
    </div>
  );
}
