import {
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { describeProblem } from "../errors";
import { InlineNotice } from "../../../ui/InlineNotice";
import { SendIcon, StopIcon } from "./icons";
import styles from "./AgentPanel.module.css";

interface Props {
  /** Why the box is closed, if it is: shown instead of failing silently. */
  closedReason: string | null;
  /** In plan mode the agent reads and plans only; the hint says so. */
  planMode?: boolean;
  running: boolean;
  buildPreviewAvailable?: boolean;
  /** Controls that sit in the message box's toolbar, such as the Agent drives switch. */
  lead?: ReactNode;
  onSend: (text: string) => Promise<void>;
  onStop: () => void;
}

/** The message prefix that tells the server which kind of project to build. */
const STACK_PREFIX: Record<string, string> = {
  static: "build-preview",
  "full-stack": "build-full-stack",
  react: "build-react",
};

/** The message box. Ctrl or Cmd with Enter sends; Esc, while the agent works, stops it. */
export function Composer({
  closedReason,
  planMode = false,
  running,
  buildPreviewAvailable = false,
  lead,
  onSend,
  onStop,
}: Props) {
  const [text, setText] = useState("");
  const [buildPreview, setBuildPreview] = useState(false);
  const [stack, setStack] = useState("static");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const hintId = useId();
  const box = useRef<HTMLTextAreaElement>(null);
  // The box grows with what is typed, up to a cap, then scrolls inside itself.
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [text]);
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
          ? `/${STACK_PREFIX[stack] ?? "build-preview"} ${value}`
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

  const canBuild = buildPreviewAvailable && !planMode;
  return (
    <form className={styles.composer} onSubmit={submit}>
      <div className={styles.card} data-disabled={disabled}>
        {canBuild && (
          <div className={styles.chips}>
            <label className={styles.chip} data-on={buildPreview}>
              <input
                type="checkbox"
                checked={buildPreview}
                disabled={disabled}
                onChange={(event) =>
                  setBuildPreview(event.currentTarget.checked)
                }
              />
              Build and preview
            </label>
            {buildPreview && (
              <label className={styles.chip}>
                Project stack
                <select
                  value={stack}
                  disabled={disabled}
                  onChange={(event) => setStack(event.currentTarget.value)}
                >
                  <option value="static">Static</option>
                  <option value="full-stack">Full stack</option>
                  <option value="react">React</option>
                </select>
              </label>
            )}
          </div>
        )}
        <label htmlFor={`${hintId}-box`} className={styles.srOnly}>
          Message the agent
        </label>
        <textarea
          ref={box}
          id={`${hintId}-box`}
          rows={2}
          value={text}
          disabled={disabled}
          aria-describedby={hintId}
          placeholder={
            planMode
              ? "Describe what to plan"
              : "Ask the agent to build or change anything"
          }
          onChange={(event) => setText(event.target.value)}
          onKeyDown={onKeyDown}
        />
        <div className={styles.toolbar}>
          <div className={styles.lead}>{lead}</div>
          <div className={styles.actions}>
            {running && (
              <button
                type="button"
                className={styles.round}
                onClick={onStop}
                aria-label="Stop"
                aria-keyshortcuts="Escape"
                title="Stop (Esc)"
              >
                <StopIcon />
              </button>
            )}
            <button
              type="submit"
              className={`${styles.round} ${styles.send}`}
              aria-label="Send"
              title="Send (Ctrl+Enter)"
              disabled={disabled || text.trim() === ""}
            >
              <SendIcon />
            </button>
          </div>
        </div>
      </div>
      <p id={hintId} className={styles.hint}>
        {closedReason ??
          (planMode
            ? "Plan mode: the agent reads and plans, and changes nothing. Ctrl+Enter sends."
            : "Ctrl+Enter sends. Esc stops the agent while it works.")}
      </p>
      {error && <InlineNotice tone="danger">{error}</InlineNotice>}
    </form>
  );
}
