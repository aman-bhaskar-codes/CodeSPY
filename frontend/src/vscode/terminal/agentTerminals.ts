import { getService } from "@codingame/monaco-vscode-api";
import { Emitter } from "@codingame/monaco-vscode-api/vscode/vs/base/common/event";
import { IEmbedderTerminalService } from "@codingame/monaco-vscode-api/vscode/vs/workbench/services/terminal/common/embedderTerminalService.service";
import { useAgentSessions } from "../../features/agent/state/agentSessionStore";
import type { ToolView } from "../../features/agent/state/viewModel";
import {
  COMMAND_TOOLS,
  finishLine,
  RED,
  RESET,
  terminalName,
  toTerminalText,
} from "./agentTerminalText";

interface Shown {
  write: Emitter<string>;
  /** Text written before the terminal is ready to show it: it is held and written on open. */
  held: string[];
  ready: boolean;
  stdout: number;
  stderr: number;
  finished: boolean;
}

/**
 * Every command the agent runs appears as a read-only terminal named `Agent: <command>` that streams its output (standard error in red)
 * and ends with the outcome the agent reported. It is a view of the session's own events, the same text as the Command Output view; nothing
 * is run from here. A finished terminal stays open until the person closes it, so the output can be read.
 */
export async function startAgentTerminals(
  sessionId: string,
): Promise<{ dispose(): void }> {
  const embedder = await getService(IEmbedderTerminalService);
  const shown = new Map<string, Shown>();

  const open = (tool: ToolView): Shown => {
    const write = new Emitter<string>();
    const entry: Shown = {
      write,
      held: [],
      ready: false,
      stdout: 0,
      stderr: 0,
      finished: false,
    };
    // An embedder terminal has no input: it can only be written to, which is what makes it read-only.
    embedder.createTerminal({
      name: terminalName(tool),
      pty: {
        onDidWrite: write.event,
        open: () => {
          entry.ready = true;
          for (const text of entry.held.splice(0)) write.fire(text);
        },
        close: () => undefined,
      },
    });
    return entry;
  };

  const emit = (entry: Shown, text: string) => {
    if (entry.ready) entry.write.fire(text);
    else entry.held.push(text);
  };

  const apply = () => {
    const session = useAgentSessions.getState().sessions[sessionId];
    for (const tool of Object.values(session?.tools ?? {})) {
      if (!COMMAND_TOOLS.has(tool.tool) || tool.status === "proposed") continue;
      let entry = shown.get(tool.id);
      if (!entry) {
        entry = open(tool);
        shown.set(tool.id, entry);
      }
      if (tool.stdout.length > entry.stdout) {
        emit(entry, toTerminalText(tool.stdout.slice(entry.stdout)));
        entry.stdout = tool.stdout.length;
      }
      if (tool.stderr.length > entry.stderr) {
        entry.write.fire(
          `${RED}${toTerminalText(tool.stderr.slice(entry.stderr))}${RESET}`,
        );
        entry.stderr = tool.stderr.length;
      }
      if (tool.status !== "running" && !entry.finished) {
        entry.finished = true;
        emit(entry, finishLine(tool));
      }
    }
  };
  apply();
  const stop = useAgentSessions.subscribe(apply);
  return {
    dispose() {
      stop();
      for (const entry of shown.values()) {
        entry.write.dispose();
      }
      shown.clear();
    },
  };
}
