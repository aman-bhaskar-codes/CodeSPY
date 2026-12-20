import type { AgentEvent } from "../../features/agent/protocol";

/**
 * "Agent drives": when the person turns it on, the agent's `workbench_action` calls move the editor
 * (open a file, reveal lines, show a diff, focus the terminal, open the preview, show Problems).
 *
 * The bridge only reads the proposal event, validates the arguments again (the server checked them,
 * but this is the part that touches the person's screen), and calls the handlers it was given. It
 * never writes, never runs a command and never navigates anywhere outside the workbench.
 */
export type WorkbenchAction =
  | { action: "open_file"; path: string }
  | { action: "reveal_range"; path: string; startLine: number; endLine: number }
  | { action: "show_diff"; path: string }
  | { action: "show_terminal" }
  | { action: "show_preview"; port: number }
  | { action: "show_problems" };

export interface WorkbenchHandlers {
  openFile(path: string): Promise<void> | void;
  revealRange(
    path: string,
    startLine: number,
    endLine: number,
  ): Promise<void> | void;
  showDiff(path: string): Promise<void> | void;
  showTerminal(): Promise<void> | void;
  showPreview(port: number): Promise<void> | void;
  showProblems(): Promise<void> | void;
}

const TOOL = "workbench_action";
const MAX_LINE = 10_000_000;

/** A workspace-relative path with no traversal, no drive or scheme, and no hidden segments that matter. */
export function safePath(value: unknown): string | null {
  if (typeof value !== "string" || value.length === 0 || value.length > 512)
    return null;
  if (value.startsWith("/") || value.includes("\\") || value.includes("\0"))
    return null;
  if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(value)) return null;
  const parts = value.split("/");
  if (parts.some((part) => part === "" || part === "." || part === ".."))
    return null;
  return parts.join("/");
}

function line(value: unknown): number | null {
  return typeof value === "number" &&
    Number.isInteger(value) &&
    value >= 1 &&
    value <= MAX_LINE
    ? value
    : null;
}

/** Reads the proposal's argument text. Anything unexpected is no action, not an error. */
export function parseWorkbenchAction(
  argsPreview: string | undefined,
): WorkbenchAction | null {
  if (!argsPreview) return null;
  let raw: unknown;
  try {
    raw = JSON.parse(argsPreview);
  } catch {
    return null;
  }
  if (typeof raw !== "object" || raw === null || Array.isArray(raw))
    return null;
  const args = raw as Record<string, unknown>;
  switch (args.action) {
    case "open_file":
    case "show_diff": {
      const path = safePath(args.path);
      return path ? { action: args.action, path } : null;
    }
    case "reveal_range": {
      const path = safePath(args.path);
      const start = line(args.start_line);
      const end = args.end_line === undefined ? start : line(args.end_line);
      if (!path || start === null || end === null || end < start) return null;
      return { action: "reveal_range", path, startLine: start, endLine: end };
    }
    case "show_terminal":
      return { action: "show_terminal" };
    case "show_problems":
      return { action: "show_problems" };
    case "show_preview": {
      const port = args.port;
      return typeof port === "number" &&
        Number.isInteger(port) &&
        port >= 1024 &&
        port <= 65535
        ? { action: "show_preview", port }
        : null;
    }
    default:
      return null;
  }
}

export interface BridgeOptions {
  /** Read on every event: the toggle can change at any time. */
  enabled: () => boolean;
  handlers: WorkbenchHandlers;
  /** At most this many moves per window, so a runaway loop cannot make the screen jump about. */
  maxPerWindow?: number;
  windowMs?: number;
  now?: () => number;
  /** After the person types or clicks in the editor, moves wait this long (follow-mode). */
  pauseAfterUserMs?: number;
  onError?: (error: unknown) => void;
}

/** A tool call as the session store holds it. */
export interface ToolCallRef {
  id: string;
  tool: string;
  argsPreview: string;
}

export interface WorkbenchBridge {
  handle(event: AgentEvent): Promise<boolean>;
  handleCall(call: ToolCallRef): Promise<boolean>;
  /** The person is working in the editor: skip moves for a moment so the agent never takes their cursor. */
  userActive(): void;
  /** Forget which calls were seen (a new session). */
  reset(): void;
}

export function createWorkbenchBridge(options: BridgeOptions): WorkbenchBridge {
  const seen = new Set<string>();
  const stamps: number[] = [];
  const max = options.maxPerWindow ?? 20;
  const windowMs = options.windowMs ?? 10_000;
  const now = options.now ?? Date.now;
  const pauseMs = options.pauseAfterUserMs ?? 3000;
  let pausedUntil = 0;
  return {
    userActive() {
      pausedUntil = now() + pauseMs;
    },
    reset() {
      seen.clear();
      stamps.length = 0;
    },
    async handle(event) {
      if (event.type !== "tool.call.proposed") return false;
      const p = event.payload as {
        tool?: unknown;
        tool_call_id?: unknown;
        args_preview?: unknown;
      };
      if (
        typeof p.tool !== "string" ||
        typeof p.tool_call_id !== "string" ||
        typeof p.args_preview !== "string"
      )
        return false;
      return this.handleCall({
        id: p.tool_call_id,
        tool: p.tool,
        argsPreview: p.args_preview,
      });
    },
    async handleCall(call) {
      if (call.tool !== TOOL) return false;
      if (seen.has(call.id)) return false;
      seen.add(call.id); // seen even when off: a replayed call must not move the screen later
      if (!options.enabled()) return false;
      const action = parseWorkbenchAction(call.argsPreview);
      if (!action) return false;
      const t = now();
      if (t < pausedUntil) return false; // the person is working in the editor
      while (stamps.length > 0 && t - stamps[0] > windowMs) stamps.shift();
      if (stamps.length >= max) return false;
      stamps.push(t);
      const h = options.handlers;
      try {
        switch (action.action) {
          case "open_file":
            await h.openFile(action.path);
            break;
          case "reveal_range":
            await h.revealRange(action.path, action.startLine, action.endLine);
            break;
          case "show_diff":
            await h.showDiff(action.path);
            break;
          case "show_terminal":
            await h.showTerminal();
            break;
          case "show_preview":
            await h.showPreview(action.port);
            break;
          case "show_problems":
            await h.showProblems();
            break;
        }
        return true;
      } catch (error) {
        options.onError?.(error);
        return false;
      }
    },
  };
}
