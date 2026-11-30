import * as vscode from "vscode";
import { getService } from "@codingame/monaco-vscode-api";
import { Emitter } from "@codingame/monaco-vscode-api/vscode/vs/base/common/event";
import type { URI } from "@codingame/monaco-vscode-api/vscode/vs/base/common/uri";
import { ITimelineService } from "@codingame/monaco-vscode-api/vscode/vs/workbench/contrib/timeline/common/timeline.service";
import { api } from "../../api/client";
import {
  createAgentCommands,
  type RestoreScope,
} from "../../features/agent/commands";
import { useAgentSessions } from "../../features/agent/state/agentSessionStore";
import { entriesForFile, timelineSignature } from "./items";

const SOURCE = "codespy.checkpoints";
const RESTORE = "codespy.checkpoint.restore";

const SCOPES: { label: string; detail: string; scope: RestoreScope }[] = [
  {
    label: "Files",
    detail: "Put the workspace files back as they were; keep the conversation",
    scope: "files",
  },
  {
    label: "Conversation",
    detail: "Rewind the conversation; keep the files as they are now",
    scope: "conversation",
  },
  {
    label: "Files and conversation",
    detail: "Go back to that point completely",
    scope: "both",
  },
];

/**
 * The Timeline view for a workspace file (plan section 13.5): each revision of the session that changed it, with the agent's
 * checkpoint names. Choosing an entry that is a restore point asks what to put back and restores the checkpoint.
 */
export async function startCheckpointTimeline(
  sessionId: string,
  workspaceScheme: string,
): Promise<vscode.Disposable> {
  const service = await getService(ITimelineService);
  const changed = new Emitter<readonly URI[] | undefined>();
  const opened = Date.now();
  let last = "";
  const unsubscribe = useAgentSessions.subscribe((state) => {
    const next = timelineSignature(state.sessions[sessionId]);
    if (next !== last) {
      last = next;
      changed.fire(undefined);
    }
  });

  const command = vscode.commands.registerCommand(
    RESTORE,
    async (checkpointId: string, label: string) => {
      const choice = await vscode.window.showQuickPick(SCOPES, {
        title: `Restore checkpoint: ${label}`,
        placeHolder: "What should be put back?",
      });
      if (!choice) return;
      const sure = await vscode.window.showWarningMessage(
        `Restore "${label}"? ${choice.detail}.`,
        { modal: true },
        "Restore",
      );
      if (sure !== "Restore") return;
      try {
        const session = await api.session();
        await createAgentCommands(session.csrf_token).restoreCheckpoint(
          sessionId,
          checkpointId,
          choice.scope,
        );
      } catch {
        void vscode.window.showErrorMessage(
          "The checkpoint could not be restored. The session may be busy; try again when it is idle.",
        );
      }
    },
  );

  const provider = service.registerTimelineProvider({
    id: SOURCE,
    label: "CodeSPY Checkpoints",
    scheme: workspaceScheme,
    onDidChange: changed.event,
    async provideTimeline(uri) {
      const view = useAgentSessions.getState().sessions[sessionId];
      const items = entriesForFile(view, uri.path, opened).map((e) => ({
        handle: e.handle,
        source: SOURCE,
        label: e.label,
        description: e.description,
        tooltip: e.tooltip,
        timestamp: e.timestamp,
        command: e.checkpointId
          ? {
              id: RESTORE,
              title: "Restore checkpoint…",
              arguments: [e.checkpointId, e.label],
            }
          : undefined,
      }));
      return { source: SOURCE, items };
    },
    dispose() {
      changed.dispose();
    },
  });
  return {
    dispose() {
      unsubscribe();
      provider.dispose();
      command.dispose();
    },
  };
}
