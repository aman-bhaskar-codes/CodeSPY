import { createRoot } from "react-dom/client";
import { AgentConnector } from "../../features/agent/slots";

let started: string | null = null;

/**
 * Keeps the named session's view current for as long as the page lives, whichever agent views are open. The connector
 * renders nothing; it fills the shared store that the Agent, Evidence and Command Output views read, and puts the
 * session's claims into the editor gutter. One connection per page, so a view being hidden never drops the stream.
 */
export function startSessionConnector(sessionId: string): void {
  if (started === sessionId) return;
  started = sessionId;
  createRoot(document.createElement("div")).render(
    <AgentConnector sessionId={sessionId} />,
  );
}
