import {
  registerCustomView,
  ViewContainerLocation,
} from "@codingame/monaco-vscode-workbench-service-override";
import { createRoot } from "react-dom/client";
import { useEffect, useMemo, useRef, useState } from "react";
import * as vscode from "vscode";
import { getService } from "@codingame/monaco-vscode-api";
import { IWorkspaceContextService } from "@codingame/monaco-vscode-api/services";
import { api } from "../../api/client";
import { createAgentCommands } from "../../features/agent/commands";
import { AgentPanel } from "../../features/agent/panel/AgentPanel";
import { AgentPanelSlot } from "../../features/agent/slots";
import { OpenSourceContext } from "../../features/agent/panel/openSource";
import { AfterServices } from "./afterServices";
import { openInWorkbench } from "./openInWorkbench";
import { AgentDrivesControl } from "../agent/AgentDrivesControl";
import {
  createWorkbenchBridge,
  type WorkbenchHandlers,
} from "../agent/workbenchBridge";
import { WORKSPACE_SCHEME } from "../providers/realFs";
import { sessionFromLocation } from "../providers/sessionLocation";
import type { AgentCommands } from "../../features/agent/commands";
import { foldEvents } from "../../features/agent/state/reduceAgentEvent";
import { useAgentSessions } from "../../features/agent/state/agentSessionStore";
import "../../styles/tokens.css";
import "../theme/bridge.css";

import recording from "../../features/agent/fixtures/happy-path.json";
import type { AgentEvent } from "../../features/agent/protocol";

const SESSION = recording.session_id;

/** A recorded session folded to its end: what the existing React agent panel shows with no backend. */
const view = foldEvents(SESSION, recording.events as unknown as AgentEvent[]);

const offline = async () => undefined;
const commands: AgentCommands = {
  sendMessage: offline,
  loadFrames: async () => [],
  answerApproval: offline,
  decidePatch: offline,
  interrupt: offline,
  setMode: offline,
  setTakeOver: offline,
  restoreCheckpoint: offline,
  readFile: async (_id, path) => ({
    path,
    content: "",
    sha256: "0".repeat(64),
    size: 0,
    revision: 0,
  }),
  writeFile: async (_id, file) => ({
    path: file.path,
    sha256: "0".repeat(64),
    revision: 1,
  }),
};

/**
 * The live session named in the address: the same connector and panel the classic shell uses (stream with resume,
 * messages, approvals, hunk review, checkpoints), commands carrying the signed-in person's CSRF token.
 */
function ConnectedAgent({ sessionId }: { sessionId: string }) {
  const [commands, setCommands] = useState<ReturnType<
    typeof createAgentCommands
  > | null>(null);
  const [failed, setFailed] = useState(false);
  const [remote, setRemote] = useState(false);
  const [drives, setDrives] = useState(false);
  const drivesRef = useRef(false);
  const tools = useAgentSessions((state) => state.sessions[sessionId]?.tools);
  const bridge = useMemo(() => {
    const show = async (command: string) => {
      await vscode.commands.executeCommand(command);
    };
    const handlers: WorkbenchHandlers = {
      openFile: (path) => openInWorkbench(path, 1),
      revealRange: async (path, start, end) => {
        await vscode.window.showTextDocument(
          vscode.Uri.from({ scheme: WORKSPACE_SCHEME, path: `/${path}` }),
          {
            selection: new vscode.Range(start - 1, 0, end - 1, 0),
            preview: true,
          },
        );
      },
      showDiff: () => show("workbench.view.scm"),
      showTerminal: () => show("workbench.action.terminal.focus"),
      showProblems: () => show("workbench.actions.view.problems"),
      showPreview: async (port) => {
        const { showLivePreview } = await import("../editors/livePreview");
        await showLivePreview(sessionId, port, "/");
      },
    };
    return createWorkbenchBridge({
      enabled: () => drivesRef.current,
      handlers,
    });
  }, [sessionId]);
  useEffect(() => {
    drivesRef.current = drives;
  }, [drives]);
  useEffect(() => {
    // Follow-mode: the person's own typing or clicking pauses the agent's moves for a moment.
    const watch = vscode.window.onDidChangeTextEditorSelection((event) => {
      if (
        event.kind === vscode.TextEditorSelectionChangeKind.Keyboard ||
        event.kind === vscode.TextEditorSelectionChangeKind.Mouse
      )
        bridge.userActive();
    });
    return () => watch.dispose();
  }, [bridge]);
  useEffect(() => {
    // Calls that were already in the log when the switch went on are marked seen, never replayed.
    for (const tool of Object.values(tools ?? {}))
      void bridge.handleCall({
        id: tool.id,
        tool: tool.tool,
        argsPreview: tool.argsPreview,
      });
  }, [bridge, tools, drives]);
  const previewLaunch = useAgentSessions(
    (state) =>
      Object.values(state.sessions[sessionId]?.tools ?? {})
        .filter(
          (tool) =>
            (tool.tool === "start_static_preview" ||
              tool.tool === "start_full_stack_preview") &&
            tool.status === "ok",
        )
        .at(-1)?.id,
  );
  useEffect(() => {
    if (!remote || !previewLaunch) return;
    const key = `codespy.preview.opened.${sessionId}.${previewLaunch}`;
    if (sessionStorage.getItem(key)) return;
    sessionStorage.setItem(key, "1");
    void import("../editors/livePreview")
      .then(({ showLivePreview }) => showLivePreview(sessionId, 3000, "/"))
      .catch(() => {
        sessionStorage.removeItem(key);
        void vscode.window.showErrorMessage(
          "The dev server started. Open Live preview on port 3000.",
        );
      });
  }, [previewLaunch, remote, sessionId]);
  useEffect(() => {
    let live = true;
    Promise.all([api.session(), getService(IWorkspaceContextService)])
      .then(([session, workspace]) => {
        if (!live) return;
        setRemote(
          workspace
            .getWorkspace()
            .folders.some((folder) => folder.uri.scheme === "vscode-remote"),
        );
        setCommands(createAgentCommands(session.csrf_token));
      })
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, []);
  if (failed)
    return (
      <p style={{ padding: 12 }}>
        The agent could not be reached. Reload to try again.
      </p>
    );
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        width: "100%",
        height: "100%",
        minWidth: 0,
        overflow: "hidden",
      }}
    >
      {commands ? (
        <OpenSourceContext.Provider value={openInWorkbench}>
          <AgentPanelSlot
            sessionId={sessionId}
            commands={commands}
            buildPreviewAvailable={remote}
            composerLead={
              <AgentDrivesControl
                compact
                sessionId={sessionId}
                commands={commands}
                onChange={setDrives}
              />
            }
            workspaceActions={[
              {
                label: "New file",
                run: () =>
                  vscode.commands.executeCommand(
                    "workbench.action.files.newUntitledFile",
                  ),
              },
              {
                label: "Terminal",
                run: () =>
                  vscode.commands.executeCommand(
                    "workbench.action.terminal.focus",
                  ),
              },
              ...(remote
                ? [
                    {
                      label: "Live preview",
                      run: async () => {
                        const { openLivePreview } =
                          await import("../editors/livePreview");
                        await openLivePreview(sessionId);
                      },
                    },
                    {
                      label: "Preview ports",
                      run: () =>
                        vscode.commands.executeCommand(
                          "~remote.forwardedPorts.focus",
                        ),
                    },
                  ]
                : []),
            ]}
          />
        </OpenSourceContext.Provider>
      ) : null}
    </div>
  );
}

/** V6b: the existing React `AgentPanel` mounted as a view in the secondary side bar. */
registerCustomView({
  id: "codespy.agent",
  name: "Agent",
  order: 0,
  location: ViewContainerLocation.AuxiliaryBar,
  renderBody(container: HTMLElement) {
    container.style.height = "100%";
    container.style.overflow = "auto";
    const root = createRoot(container);
    const named = sessionFromLocation(window.location.search);
    if (named) {
      root.render(
        <AfterServices>
          <ConnectedAgent sessionId={named.sessionId} />
        </AfterServices>,
      );
      return { dispose: () => root.unmount() };
    }
    root.render(
      <AgentPanel
        sessionId={SESSION}
        view={view}
        connection={{ state: "open", lastSeq: 0 } as never}
        commands={commands}
        onReview={() => undefined}
      />,
    );
    return { dispose: () => root.unmount() };
  },
});
