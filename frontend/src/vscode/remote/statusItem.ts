import * as vscode from "vscode";

/**
 * Shown when the session's dev environment did not answer in time: the workbench runs on the built-in file systems and
 * terminal, and the person can try again (a reload asks the gateway once more, which keeps starting the server).
 */
export function showDevEnvironmentItem(): vscode.Disposable {
  const command = vscode.commands.registerCommand(
    "codespy.retryDevEnvironment",
    () => window.location.reload(),
  );
  const item = vscode.window.createStatusBarItem(
    vscode.StatusBarAlignment.Left,
    100,
  );
  item.text = "$(sync) Dev environment: still starting";
  item.tooltip =
    "The dev environment is not ready yet. This editor uses the built-in files and terminal. Select to try again.";
  item.command = "codespy.retryDevEnvironment";
  item.show();
  return vscode.Disposable.from(command, item);
}
