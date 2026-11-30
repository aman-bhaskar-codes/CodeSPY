import {
  SimpleTerminalBackend,
  SimpleTerminalProcess,
  type ITerminalChildProcess,
} from "@codingame/monaco-vscode-terminal-service-override";
import * as vscode from "vscode";
import { sessionFromLocation } from "../providers/sessionLocation";
import { debounce, signalKeys } from "./signals";
import {
  connectTerminal,
  type TerminalConnection,
} from "../../features/terminal/terminalConnection";

/** What the terminal says when no session is open, so a person is told instead of seeing a dead connection. */
export const NO_SESSION_MESSAGE =
  "[Open an agent session to use a terminal: it runs in that session's sandbox.]";

/**
 * VS Code's Terminal view over the CodeSPY terminal WebSocket: the same client the React terminal uses
 * (`features/terminal/terminalConnection.ts`), so the server side is unchanged.
 */
export class CodeSpyTerminalBackend extends SimpleTerminalBackend {
  /** The session the address names (`?session=`), or `null`; the terminal runs in that session's sandbox. */
  constructor(
    private readonly sessionId: string | null = sessionFromLocation(
      window.location.search,
    )?.sessionId ?? null,
  ) {
    super();
  }

  override getDefaultSystemShell = async (): Promise<string> => "bash";
  override createProcess = async (): Promise<ITerminalChildProcess> => {
    const data = new vscode.EventEmitter<string>();
    const sessionId = this.sessionId;
    const decoder = new TextDecoder();
    let connection: TerminalConnection | null = null;
    class Process extends SimpleTerminalProcess {
      async start(): Promise<undefined> {
        if (!sessionId) {
          setTimeout(() => data.fire(`\r\n${NO_SESSION_MESSAGE}\r\n`), 0);
          return undefined;
        }
        connection = connectTerminal({
          sessionId,
          cols: 80,
          rows: 24,
          onOutput: (bytes) =>
            data.fire(decoder.decode(bytes, { stream: true })),
          onExit: (exit) =>
            data.fire(
              `\r\n[the shell ended${exit.code === null ? "" : ` with status ${exit.code}`}]\r\n`,
            ),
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
      private readonly sendResize = debounce(
        (cols: number, rows: number) => connection?.resize(cols, rows),
        100,
      );
      resize(cols: number, rows: number): void {
        this.sendResize(cols, rows);
      }
      override clearBuffer(): void {}
      override sendSignal(signal: string): void {
        const keys = signalKeys(signal);
        if (keys !== null) connection?.send(keys);
      }
    }
    return new Process(1, 1, "/workspace", data.event);
  };
}
