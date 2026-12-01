import { lazy, Suspense, useRef, useState } from "react";
import { Button } from "../../ui/Button";
import { InlineNotice } from "../../ui/InlineNotice";
import type { TerminalExit } from "./terminalConnection";
import type { TerminalHandle } from "./TerminalView";
import styles from "./Terminal.module.css";

const TerminalView = lazy(() => import("./TerminalView"));

export const MAX_TERMINALS = 2; // the server's limit for one session

interface Entry {
  id: number;
  title: string;
  state: "running" | "ended";
  note: string | null;
}

function describeExit(exit: TerminalExit): string {
  if (exit.endedBy === "lifetime") return "Ended: it reached its time limit.";
  if (exit.endedBy === "idle") return "Ended: it was idle for too long.";
  if (exit.endedBy === "disk")
    return "Ended: the workspace grew past its size limit.";
  return exit.code === null ? "Ended." : `Ended with exit status ${exit.code}.`;
}

/**
 * The person's own terminals in the session's sandbox. Each tab is a shell; they stay running (and keep
 * their scrollback) while another tab, or another panel view, is showing. Output is never stored.
 */
export function TerminalPanel({ sessionId }: { sessionId: string }) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [active, setActive] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const next = useRef(1);
  const handles = useRef(new Map<number, TerminalHandle>());

  function add() {
    if (entries.length >= MAX_TERMINALS) {
      setNotice(
        `A session can have ${MAX_TERMINALS} terminals. Close one to open another.`,
      );
      return;
    }
    const id = next.current++;
    setNotice(null);
    setEntries((all) => [
      ...all,
      { id, title: `Terminal ${id}`, state: "running", note: null },
    ]);
    setActive(id);
  }
  function update(id: number, patch: Partial<Entry>) {
    setEntries((all) => all.map((e) => (e.id === id ? { ...e, ...patch } : e)));
  }
  function remove(id: number) {
    setEntries((all) => all.filter((e) => e.id !== id));
    setActive((now) =>
      now === id ? (entries.find((e) => e.id !== id)?.id ?? null) : now,
    );
    setNotice(null);
  }
  async function copy() {
    const text =
      (active !== null && handles.current.get(active)?.selection()) || "";
    if (!text) {
      setNotice("Select some terminal text first.");
      return;
    }
    try {
      await navigator.clipboard.writeText(text);
      setNotice("Copied.");
    } catch {
      setNotice("The browser did not allow copying.");
    }
  }

  const current = entries.find((e) => e.id === active);
  return (
    <section aria-label="Terminal" className={styles.panel}>
      <div className={styles.bar}>
        <div role="tablist" aria-label="Terminals" className={styles.tabs}>
          {entries.map((e) => (
            <Button
              key={e.id}
              role="tab"
              aria-selected={e.id === active}
              className={styles.tab}
              onClick={() => setActive(e.id)}
            >
              {e.title}
              {e.state === "ended" ? " (ended)" : ""}
            </Button>
          ))}
        </div>
        <Button onClick={add}>New terminal</Button>
        {current && (
          <>
            <span className={styles.owner}>Owner: you</span>
            <Button onClick={() => handles.current.get(current.id)?.clear()}>
              Clear
            </Button>
            <Button onClick={() => void copy()}>Copy selection</Button>
            {current.state === "running" ? (
              <Button
                intent="danger"
                onClick={() => handles.current.get(current.id)?.kill()}
              >
                Kill
              </Button>
            ) : (
              <Button onClick={() => remove(current.id)}>Close tab</Button>
            )}
          </>
        )}
      </div>
      {notice && (
        <p role="status" className={styles.note}>
          {notice}
        </p>
      )}
      {current?.note && (
        <InlineNotice tone={current.state === "ended" ? "info" : "danger"}>
          {current.note}
        </InlineNotice>
      )}
      {entries.length === 0 && (
        <p className={styles.note}>
          A terminal runs in this session&apos;s sandbox: no network, and
          changes to files appear as your edits. Output is not stored.
        </p>
      )}
      <div className={styles.stack}>
        {entries.map((e) => (
          <div key={e.id} className={styles.pane} hidden={e.id !== active}>
            <Suspense fallback={<p role="status">Loading terminal…</p>}>
              <TerminalView
                ref={(handle) => {
                  if (handle) handles.current.set(e.id, handle);
                  else handles.current.delete(e.id);
                }}
                sessionId={sessionId}
                label={e.title}
                onExit={(exit) =>
                  update(e.id, { state: "ended", note: describeExit(exit) })
                }
                onProblem={(problem) =>
                  update(e.id, { state: "ended", note: problem })
                }
              />
            </Suspense>
          </div>
        ))}
      </div>
    </section>
  );
}
