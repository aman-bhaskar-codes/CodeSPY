import * as vscode from "vscode";
import { agentProblems } from "../../features/agent/problems";
import { useAgentSessions } from "../../features/agent/state/agentSessionStore";
import { signature, toDiagnosticGroups } from "./problems";

const SOURCE = "CodeSPY agent";

/**
 * What the agent reported as wrong (failing tests, contradicted claims, failed tools, errors, edit conflicts) as entries in VS Code's
 * Problems panel and as squiggles on the lines it names. Nothing is guessed: it is the session's own report, as in the agent panel.
 */
export function startAgentDiagnostics(
  sessionId: string,
  workspaceScheme: string,
): vscode.Disposable {
  const collection =
    vscode.languages.createDiagnosticCollection("codespy-agent");
  let last = "";
  const apply = () => {
    const groups = toDiagnosticGroups(
      agentProblems(useAgentSessions.getState().sessions[sessionId]),
    );
    const next = signature(groups);
    if (next === last) return;
    last = next;
    collection.clear();
    collection.set(
      groups.map(({ path, items }): [vscode.Uri, vscode.Diagnostic[]] => [
        vscode.Uri.from({
          scheme: workspaceScheme,
          path: path ? `/${path}` : "/",
        }),
        items.map((item) => {
          const line = item.line ? item.line - 1 : 0;
          const range = item.line
            ? new vscode.Range(line, 0, line, 1000)
            : new vscode.Range(0, 0, 0, 0);
          const diagnostic = new vscode.Diagnostic(
            range,
            item.message,
            item.severity === "error"
              ? vscode.DiagnosticSeverity.Error
              : vscode.DiagnosticSeverity.Warning,
          );
          diagnostic.source = SOURCE;
          diagnostic.code = item.code;
          return diagnostic;
        }),
      ]),
    );
  };
  apply();
  const stop = useAgentSessions.subscribe(apply);
  return {
    dispose() {
      stop();
      collection.dispose();
    },
  };
}
