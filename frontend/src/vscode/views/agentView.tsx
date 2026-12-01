import {
  registerCustomView,
  ViewContainerLocation,
} from "@codingame/monaco-vscode-workbench-service-override";
import { createRoot } from "react-dom/client";
import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { createAgentCommands } from "../../features/agent/commands";
import { AgentPanel } from "../../features/agent/panel/AgentPanel";
import { AgentPanelSlot } from "../../features/agent/slots";
import { OpenSourceContext } from "../../features/agent/panel/openSource";
import { openInWorkbench } from "./openInWorkbench";
import { sessionFromLocation } from "../providers/sessionLocation";
import type { AgentCommands } from "../../features/agent/commands";
import { foldEvents } from "../../features/agent/state/reduceAgentEvent";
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
  answerApproval: offline,
  decidePatch: offline,
  interrupt: offline,
  setMode: offline,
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
  useEffect(() => {
    let live = true;
    api
      .session()
      .then(
        (session) =>
          live && setCommands(createAgentCommands(session.csrf_token)),
      )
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
    <>
      {commands ? (
        <OpenSourceContext.Provider value={openInWorkbench}>
          <AgentPanelSlot sessionId={sessionId} commands={commands} />
        </OpenSourceContext.Provider>
      ) : null}
    </>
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
      root.render(<ConnectedAgent sessionId={named.sessionId} />);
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
