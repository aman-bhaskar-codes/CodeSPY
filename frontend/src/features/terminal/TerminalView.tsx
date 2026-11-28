import "@xterm/xterm/css/xterm.css";
import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import { useEffect, useImperativeHandle, useRef, type Ref } from "react";
import {
  connectTerminal,
  type TerminalConnection,
  type TerminalExit,
} from "./terminalConnection";
import styles from "./Terminal.module.css";

export interface TerminalHandle {
  focus: () => void;
  clear: () => void;
  /** The selected text, or "" when nothing is selected. */
  selection: () => string;
  /** End the shell now. */
  kill: () => void;
}

interface Props {
  sessionId: string;
  label: string;
  ref?: Ref<TerminalHandle>;
  onExit: (exit: TerminalExit) => void;
  onProblem: (problem: string) => void;
}

/** Keys the workbench keeps for itself so the keyboard is never trapped in the shell. */
function belongsToWorkbench(event: KeyboardEvent): boolean {
  return event.key === "F6";
}

/** xterm.js over one terminal connection. Loaded on first use, so it is never in the first bundle. */
export default function TerminalView({
  sessionId,
  label,
  ref,
  onExit,
  onProblem,
}: Props) {
  const host = useRef<HTMLDivElement>(null);
  const term = useRef<Terminal | null>(null);
  const connection = useRef<TerminalConnection | null>(null);
  const kill = useRef<() => void>(() => {});
  const callbacks = useRef({ onExit, onProblem });
  useEffect(() => {
    callbacks.current = { onExit, onProblem };
  });

  useImperativeHandle(
    ref,
    () => ({
      focus: () => term.current?.focus(),
      clear: () => term.current?.clear(),
      selection: () => term.current?.getSelection() ?? "",
      kill: () => kill.current(),
    }),
    [],
  );

  useEffect(() => {
    const element = host.current;
    if (!element) return;
    const terminal = new Terminal({
      fontFamily: "var(--cs-mono), monospace",
      fontSize: 12,
      cursorBlink: true,
      scrollback: 5000,
      screenReaderMode: true,
      allowProposedApi: false,
    });
    const fit = new FitAddon();
    terminal.loadAddon(fit);
    terminal.open(element);
    terminal.textarea?.setAttribute("aria-label", `${label} input`);
    terminal.attachCustomKeyEventHandler((event) => !belongsToWorkbench(event));
    fit.fit();
    term.current = terminal;
    let ended = false;
    let conn: TerminalConnection | null = null;
    // Connect on the next tick: a render that is thrown away at once (development double mounts)
    // must not open, and so end, a shell on the server.
    const start = setTimeout(() => {
      conn = connectTerminal({
        sessionId,
        cols: terminal.cols,
        rows: terminal.rows,
        onOutput: (bytes) => terminal.write(bytes),
        onExit: (exit) => {
          ended = true;
          callbacks.current.onExit(exit);
        },
        onProblem: (problem) => {
          ended = true;
          callbacks.current.onProblem(problem);
        },
      });
      connection.current = conn;
    }, 0);
    kill.current = () => {
      if (ended) return;
      ended = true;
      conn?.close();
      callbacks.current.onExit({ code: null, endedBy: null });
    };
    const input = terminal.onData((keys) => {
      if (!ended) conn?.send(keys);
    });
    const sizes = terminal.onResize(({ cols, rows }) =>
      conn?.resize(cols, rows),
    );
    const observer =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(() => {
            // A hidden terminal has no size; fitting it would collapse the shell's window.
            if (element.offsetWidth > 0 && element.offsetHeight > 0) fit.fit();
          });
    observer?.observe(element);
    return () => {
      observer?.disconnect();
      input.dispose();
      sizes.dispose();
      clearTimeout(start);
      conn?.close();
      terminal.dispose();
      term.current = null;
      connection.current = null;
    };
  }, [sessionId, label]);

  return (
    <div
      ref={host}
      className={styles.screen}
      role="region"
      aria-label={label}
    />
  );
}
