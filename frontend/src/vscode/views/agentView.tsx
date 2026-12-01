import {
  registerCustomView,
  ViewContainerLocation,
} from "@codingame/monaco-vscode-workbench-service-override";
import { createRoot } from "react-dom/client";
import { AgentPanel } from "../../features/agent/panel/AgentPanel";
import type { AgentCommands } from "../../features/agent/commands";
import { foldEvents } from "../../features/agent/state/reduceAgentEvent";
import "../../styles/tokens.css";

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
  readFile: async (_id, path) => ({ path, content: "", sha256: "0".repeat(64), size: 0, revision: 0 }),
  writeFile: async (_id, file) => ({ path: file.path, sha256: "0".repeat(64), revision: 1 }),
};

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
