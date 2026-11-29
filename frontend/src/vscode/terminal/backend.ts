import {
  SimpleTerminalBackend,
  SimpleTerminalProcess,
  type ITerminalChildProcess,
} from "@codingame/monaco-vscode-terminal-service-override";
import * as vscode from "vscode";
import {
  connectTerminal,
  type TerminalConnection,
} from "../../features/terminal/terminalConnection";

/** The session the spike's terminal talks to (the real value comes from the session boundary in VSC-1). */
export const SPIKE_SESSION = "10000000-0000-4000-8000-0000000000c1";

/**
 * VS Code's Terminal view over the CodeSPY terminal WebSocket: the same client the React terminal uses
 * (`features/terminal/terminalConnection.ts`), so the server side is unchanged.
 */
export class CodeSpyTerminalBackend extends SimpleTerminalBackend {
  override getDefaultSystemShell = async (): Promise<string> => "bash";
  override createProcess = async (): Promise<ITerminalChildProcess> => {
    const data = new vscode.EventEmitter<string>();
    const decoder = new TextDecoder();
    let connection: TerminalConnection | null = null;
    class Process extends SimpleTerminalProcess {
      async start(): Promise<undefined> {
        connection = connectTerminal({
          sessionId: SPIKE_SESSION,
          cols: 80,
          rows: 24,
          onOutput: (bytes) => data.fire(decoder.decode(bytes, { stream: true })),
          onExit: (exit) =>
            data.fire(`\r\n[the shell ended${exit.code === null ? "" : ` with status ${exit.code}`}]\r\n`),
          onProblem: (problem) => data.fire(`\r\n[${problem}]\r\n`),
        });
        return undefined;
      }
      override shutdown(): void {
        connection?.close();
      }
      override input(keys: string): void {
        connection?.send(keys);
      }
      resize(cols: number, rows: number): void {
        connection?.resize(cols, rows);
      }
      override clearBuffer(): void {}
      override sendSignal(): void {}
    }
    return new Process(1, 1, "/workspace", data.event);
  };
}
