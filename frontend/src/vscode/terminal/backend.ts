import {
  SimpleTerminalBackend,
  SimpleTerminalProcess,
  type ITerminalChildProcess,
} from "@codingame/monaco-vscode-terminal-service-override";
import * as vscode from "vscode";

/** Placeholder: the real backend (a WebSocket to the session sandbox) is added below. */
export class CodeSpyTerminalBackend extends SimpleTerminalBackend {
  override getDefaultSystemShell = async (): Promise<string> => "bash";
  override createProcess = async (): Promise<ITerminalChildProcess> => {
    const data = new vscode.EventEmitter<string>();
    class Process extends SimpleTerminalProcess {
      async start(): Promise<undefined> {
        data.fire("terminal backend placeholder\r\n");
        return undefined;
      }
      override shutdown(): void {}
      override input(): void {}
      resize(): void {}
      override clearBuffer(): void {}
      override sendSignal(): void {}
    }
    return new Process(1, 1, "/", data.event);
  };
}
