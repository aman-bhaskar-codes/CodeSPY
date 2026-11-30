import * as vscode from "vscode";
import type { FsApi } from "../providers/fsApi";
import type { RevisionSubscribe } from "../providers/workspaceFs";
import { changeRows, debounced } from "./changes";

/**
 * The "CodeSPY" source control (plan section 13.5): a Changes group of what the session has added, modified or deleted against the
 * snapshot it started from, each opening a diff; quick diff in the editor gutter compares a file with its starting version. There is
 * no commit box yet: committing and publishing wait for the backend to support them.
 */
export function startSourceControl(options: {
  api: FsApi;
  workspaceScheme: string;
  baseScheme: string;
  subscribe: RevisionSubscribe;
}): vscode.Disposable {
  const { api, workspaceScheme, baseScheme } = options;
  const root = vscode.Uri.from({ scheme: workspaceScheme, path: "/" });
  const scm = vscode.scm.createSourceControl("codespy", "CodeSPY", root);
  scm.inputBox.visible = false;
  scm.quickDiffProvider = {
    provideOriginalResource: (uri) =>
      uri.scheme === workspaceScheme
        ? uri.with({ scheme: baseScheme })
        : undefined,
  };
  const group = scm.createResourceGroup("changes", "Changes");
  group.hideWhenEmpty = true;

  const refresh = async () => {
    try {
      const { changes } = await api.changes();
      const rows = changeRows(changes);
      scm.count = rows.length;
      group.resourceStates = rows.map(
        (row): vscode.SourceControlResourceState => {
          const current = vscode.Uri.from({
            scheme: workspaceScheme,
            path: `/${row.path}`,
          });
          const original = vscode.Uri.from({
            scheme: baseScheme,
            path: `/${row.path}`,
          });
          return {
            resourceUri: current,
            decorations: {
              tooltip: row.tooltip,
              strikeThrough: row.kind === "deleted",
            },
            command:
              row.kind === "modified"
                ? {
                    command: "vscode.diff",
                    title: "Open Changes",
                    arguments: [original, current, `${row.label} (Changes)`],
                  }
                : row.kind === "deleted"
                  ? {
                      command: "vscode.open",
                      title: "Open Original",
                      arguments: [original],
                    }
                  : {
                      command: "vscode.open",
                      title: "Open",
                      arguments: [current],
                    },
          };
        },
      );
    } catch {
      /* the next revision tries again; the list keeps what it had */
    }
  };

  const soon = debounced(() => void refresh(), 400);
  const stop = options.subscribe(() => soon());
  void refresh();
  return {
    dispose() {
      stop();
      group.dispose();
      scm.dispose();
    },
  };
}
