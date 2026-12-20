import { useEffect, useState } from "react";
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
    try {
      await commands.setTakeOver(sessionId, false);
      setEnabled(false);
      onChange(false);
    } catch {
      // The turn may still be ending; the person can turn it off again afterwards.
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      role="group"
      aria-label="Agent drives"
      style={{
        display: "flex",
        alignItems: "center",
        gap: 8,
        padding: "6px 12px",
        borderBottom: "1px solid var(--vscode-panel-border, #444)",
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
