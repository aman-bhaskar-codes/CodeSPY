import type { ToolView } from "../../features/agent/state/viewModel";

/** The agent's tools that run something in the sandbox. Each run is shown as a terminal of its own. */
export const COMMAND_TOOLS = new Set([
  "run_command",
  "run_tests",
  "start_static_preview",
  "start_full_stack_preview",
]);

export const RED = "\x1b[31m";
const DIM = "\x1b[2m";
export const RESET = "\x1b[0m";

/** Terminals want CR LF; a bare LF would stair-step the output. */
export function toTerminalText(text: string): string {
  return text.replace(/\r?\n/g, "\r\n");
}

/** The terminal's title: what the agent ran, cut to a tab's width. */
export function terminalName(
  tool: Pick<ToolView, "tool" | "argsPreview">,
): string {
  const what = tool.argsPreview.replace(/\s+/g, " ").trim() || tool.tool;
  return `Agent: ${what.length > 48 ? `${what.slice(0, 47)}…` : what}`;
}

/** The last line of a finished run: the outcome as the agent reported it. */
export function finishLine(tool: Pick<ToolView, "status" | "summary">): string {
  const outcome = tool.summary.trim() || tool.status;
  return `\r\n${DIM}[${tool.status}] ${toTerminalText(outcome)}${RESET}\r\n`;
}
