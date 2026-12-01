import {
  registerCustomView,
  ViewContainerLocation,
} from "@codingame/monaco-vscode-workbench-service-override";
import { createRoot } from "react-dom/client";
import { AgentLogSlot, AgentEvidenceSlot } from "../../features/agent/slots";
import { OpenSourceContext } from "../../features/agent/panel/openSource";
import { sessionFromLocation } from "../providers/sessionLocation";
import { openInWorkbench } from "./openInWorkbench";
import "../../styles/tokens.css";
import "../theme/bridge.css";

/** The session's claims and its command output as panel views, beside the terminal and Problems (plan section 12). */
function register(
  id: string,
  name: string,
  order: number,
  Slot: typeof AgentEvidenceSlot,
) {
  registerCustomView({
    id,
    name,
    order,
    location: ViewContainerLocation.Panel,
    renderBody(container: HTMLElement) {
      container.style.height = "100%";
      container.style.overflow = "auto";
      const named = sessionFromLocation(window.location.search);
      const root = createRoot(container);
      root.render(
        named ? (
          <OpenSourceContext.Provider value={openInWorkbench}>
            <div
              style={{
                padding: "4px 12px",
                color: "var(--cs-text)",
                font: "var(--cs-ui-size) var(--cs-font)",
              }}
            >
              <Slot sessionId={named.sessionId} />
            </div>
          </OpenSourceContext.Provider>
        ) : (
          <p style={{ padding: "8px 12px", color: "var(--cs-muted)" }}>
            Open an agent session to see this.
          </p>
        ),
      );
      return { dispose: () => root.unmount() };
    },
  });
}

register("codespy.evidence", "Evidence", 20, AgentEvidenceSlot);
register("codespy.agent.output", "Agent Output", 21, AgentLogSlot);
