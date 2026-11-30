import * as vscode from "vscode";
import { WORKSPACE_SCHEME } from "../providers/realFs";

/** Opens a workspace file at a line: what a claim chip or an evidence row does in the workbench. */
export function openInWorkbench(path: string, line: number): void {
  const at = Math.max(0, line - 1);
  void vscode.window.showTextDocument(
    vscode.Uri.from({
      scheme: WORKSPACE_SCHEME,
      path: `/${path.replace(/^\/+/, "")}`,
    }),
    {
      selection: new vscode.Range(at, 0, at, 0),
      preview: true,
    },
  );
}
