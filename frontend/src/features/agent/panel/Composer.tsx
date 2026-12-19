import {
  useEffect,
  useId,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import { describeProblem } from "../errors";
import { Button } from "../../../ui/Button";
import { InlineNotice } from "../../../ui/InlineNotice";
import styles from "./AgentPanel.module.css";

interface Props {
  /** Why the box is closed, if it is: shown instead of failing silently. */
  closedReason: string | null;
  /** In plan mode the agent reads and plans only; the hint says so. */
  planMode?: boolean;
  running: boolean;
  buildPreviewAvailable?: boolean;
  onSend: (text: string) => Promise<void>;
  onStop: () => void;
}

/** The message box. Ctrl or Cmd with Enter sends; Esc, while the agent works, stops it. */
export function Composer({
  closedReason,
  planMode = false,
  running,
  buildPreviewAvailable = false,
  onSend,
  onStop,
}: Props) {
  const [text, setText] = useState("");
  const [buildPreview, setBuildPreview] = useState(false);
  const [stack, setStack] = useState("static");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const hintId = useId();
  // After a 429 the box waits out the time the server asked for.
  const [holdOff, setHoldOff] = useState(0);
  useEffect(() => {
    if (holdOff <= 0) return;
    const timer = setTimeout(() => setHoldOff(holdOff - 1), 1000);
    return () => clearTimeout(timer);
  }, [holdOff]);
  const disabled = closedReason !== null || pending || holdOff > 0;

  async function submit(event?: FormEvent) {
    event?.preventDefault();
    const value = text.trim();
    if (!value || disabled) return;
    setPending(true);
    setError(null);
    try {
      await onSend(
        buildPreviewAvailable && !planMode && buildPreview
          ? `/${stack === "full-stack" ? "build-full-stack" : "build-preview"} ${value}`
          : value,
      );
      setText("");
      setBuildPreview(false);
    } catch (caught) {
      const problem = describeProblem(caught);
      setError(problem.message);
      if (problem.retryAfter) setHoldOff(problem.retryAfter);
    } finally {
      setPending(false);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      void submit();
    }
  }

  return (
    <form className={styles.composer} onSubmit={submit}>
      <label htmlFor={`${hintId}-box`} className={styles.srOnly}>
        Message the agent
      </label>
      <textarea
        id={`${hintId}-box`}
        rows={3}
        value={text}
        disabled={disabled}
        aria-describedby={hintId}
        placeholder="Ask the agent to change or explain something"
        onChange={(event) => setText(event.target.value)}
        onKeyDown={onKeyDown}
      />
      <p id={hintId} className={styles.muted}>
        {closedReason ??
          (planMode
            ? "Plan mode: the agent reads and plans, and changes nothing. Ctrl+Enter sends."
            : "Ctrl+Enter sends. Esc stops the agent while it works.")}
      </p>
      {error && <InlineNotice tone="danger">{error}</InlineNotice>}
      <div className={styles.actions}>
        {buildPreviewAvailable && !planMode && (
          <label>
            <input
              type="checkbox"
              checked={buildPreview}
              disabled={disabled}
              onChange={(event) => setBuildPreview(event.currentTarget.checked)}
            />
            Build and preview
          </label>
        )}
        {buildPreviewAvailable && !planMode && buildPreview && (
          <label>
            Project stack
            <select
              value={stack}
              disabled={disabled}
              onChange={(event) => setStack(event.currentTarget.value)}
            >
              <option value="static">Static</option>
              <option value="full-stack">Full stack</option>
            </select>
          </label>
        )}
        <Button
          type="submit"
          intent="primary"
          pending={pending}
          disabled={disabled || text.trim() === ""}
        >
          Send
        </Button>
        {running && (
          <Button onClick={onStop} aria-keyshortcuts="Escape">
            Stop
          </Button>
        )}
      </div>
    </form>
  );
}
