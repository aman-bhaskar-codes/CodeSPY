/**
 * The browser end of the terminal WebSocket (see backend `terminal_route.py`): binary frames are keys
 * going in and output coming out; text frames are JSON, `resize` going in and a final `exit` coming out.
 * Nothing is kept: a dropped connection ends the shell, and a new connection is a new shell.
 */

export interface TerminalExit {
  /** The shell's exit status, or null when a limit or a kill ended it. */
  code: number | null;
  endedBy: "lifetime" | "idle" | "disk" | null;
}

export interface TerminalConnection {
  send: (keys: string) => void;
  resize: (cols: number, rows: number) => void;
  close: () => void;
}

interface Options {
  sessionId: string;
  cols: number;
  rows: number;
  onOutput: (bytes: Uint8Array) => void;
  /** The shell ended (the server said how). */
  onExit: (exit: TerminalExit) => void;
  /** The connection ended without an exit message, or never opened: `problem` says what to tell the person. */
  onProblem: (problem: string) => void;
  socket?: (url: string) => WebSocket;
}

export function terminalUrl(
  sessionId: string,
  cols: number,
  rows: number,
): string {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${window.location.host}/api/v1/agent-sessions/${encodeURIComponent(sessionId)}/terminal?cols=${cols}&rows=${rows}`;
}

/** What to tell the person about a connection that closed without an exit message. */
export function describeClose(code: number): string {
  if (code === 4429)
    return "This session already has the most terminals it allows. Close one and try again.";
  if (code === 1008)
    return "The terminal was refused. Check that you are signed in and that the session has not ended.";
  return "The connection to the terminal was lost. The shell has ended.";
}

export function connectTerminal(options: Options): TerminalConnection {
  const open = options.socket ?? ((url: string) => new WebSocket(url));
  const ws = open(terminalUrl(options.sessionId, options.cols, options.rows));
  ws.binaryType = "arraybuffer";
  const encoder = new TextEncoder();
  let finished = false;
  // Keys typed while the connection is still opening are kept and sent first, in order.
  const early: Uint8Array[] = [];
  const queued = () => early.reduce((n, chunk) => n + chunk.length, 0);
  ws.onopen = () => {
    for (const chunk of early.splice(0)) ws.send(chunk);
  };
  ws.onmessage = (event: MessageEvent) => {
    if (typeof event.data === "string") {
      try {
        const message = JSON.parse(event.data) as {
          type?: string;
          code?: number | null;
          ended_by?: TerminalExit["endedBy"];
        };
        if (message.type === "exit") {
          finished = true;
          options.onExit({
            code: message.code ?? null,
            endedBy: message.ended_by ?? null,
          });
        }
      } catch {
        /* an unusable message is ignored */
      }
      return;
    }
    options.onOutput(new Uint8Array(event.data as ArrayBuffer));
  };
  ws.onclose = (event: CloseEvent) => {
    if (!finished) {
      finished = true;
      options.onProblem(describeClose(event.code));
    }
  };
  return {
    send: (keys) => {
      const bytes = encoder.encode(keys);
      if (ws.readyState === WebSocket.OPEN) ws.send(bytes);
      else if (ws.readyState === WebSocket.CONNECTING && queued() < 4096)
        early.push(bytes);
    },
    resize: (cols, rows) => {
      if (ws.readyState === WebSocket.OPEN)
        ws.send(JSON.stringify({ type: "resize", cols, rows }));
    },
    close: () => {
      finished = true;
      ws.close();
    },
  };
}
