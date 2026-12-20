import {
  registerCustomView,
  ViewContainerLocation,
} from "@codingame/monaco-vscode-workbench-service-override";
import { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api } from "../../api/client";
import {
  createAgentCommands,
  listAgentSessions,
  startAgentSession,
  type SessionSummary,
} from "../../features/agent/commands";
import { workbenchUrl } from "../open/openFolder";
import sessionsIcon from "../theme/sessions.svg?url";
import "../../styles/tokens.css";
import "../theme/bridge.css";
import { SessionManager } from "./SessionManager";
import { toRows, type SessionRow } from "./sessionRows";

const REFRESH_MS = 10_000;

/** Every session the person has, in sections; choosing one reloads the workbench onto it. */
function Sessions() {
  const [items, setItems] = useState<SessionSummary[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [loadedAt, setLoadedAt] = useState(0);
  const [csrf, setCsrf] = useState<string | null>(null);
  const load = useCallback(() => {
    listAgentSessions().then(
      (list) => {
        setItems(list);
        setLoadedAt(Date.now());
        setFailed(false);
      },
      () => setFailed(true),
    );
  }, []);
  useEffect(() => {
    load();
    const timer = window.setInterval(load, REFRESH_MS);
    api.session().then(
      (session) => setCsrf(session.csrf_token),
      () => setCsrf(null),
    );
    return () => window.clearInterval(timer);
  }, [load]);

  const current = new URLSearchParams(window.location.search).get("session");
  const rows = items ? toRows(items, loadedAt) : [];
  const needing = rows.filter((row) => row.group === "needs you").length;
  useEffect(() => {
    // Seen from any tab or panel: the page title says how many sessions need the person.
    const base = document.title.replace(/^\(\d+\) /, "");
    document.title = needing > 0 ? `(${needing}) ${base}` : base;
  }, [needing]);

  const open = (row: SessionRow) => {
    if (row.target)
      window.location.assign(
        workbenchUrl(
          {
            sessionId: row.target.sessionId,
            repositoryId: row.target.repositoryId,
            snapshotId: row.target.snapshotId,
          },
          window.location.href,
        ),
      );
  };
  const here = rows.find((row) => row.id === current)?.target ?? null;
  return (
    <div
      style={{
        font: "var(--cs-ui-size) var(--cs-font)",
        color: "var(--cs-text)",
      }}
    >
      {failed && (
        <p style={{ padding: "8px 12px", color: "var(--cs-danger)" }}>
          Sessions could not be loaded.
        </p>
      )}
      {items && rows.length === 0 && (
        <p style={{ padding: "8px 12px", color: "var(--cs-muted)" }}>
          No agent sessions yet.
        </p>
      )}
      <SessionManager
        rows={rows}
        current={current}
        onOpen={open}
        onAnswer={async (row, decision) => {
          if (!csrf || !row.waiting) throw new Error("not ready");
          await createAgentCommands(csrf).answerApproval(
            row.id,
            row.waiting.approvalId,
            decision === "approved"
              ? { decision, scope: "once" }
              : { decision },
          );
          load();
        }}
        onNew={
          here && csrf
            ? () => {
                startAgentSession(
                  csrf,
                  here.repositoryId,
                  here.snapshotId,
                ).then(
                  (started) =>
                    window.location.assign(
                      workbenchUrl(
                        {
                          sessionId: started.id,
                          repositoryId: here.repositoryId,
                          snapshotId: here.snapshotId,
                        },
                        window.location.href,
                      ),
                    ),
                  () => setFailed(true),
                );
              }
            : undefined
        }
      />
    </div>
  );
}

registerCustomView({
  id: "codespy.sessions",
  name: "Agent Sessions",
  icon: new URL(sessionsIcon, import.meta.url).toString(),
  order: 10,
  location: ViewContainerLocation.Sidebar,
  renderBody(container: HTMLElement) {
    container.style.height = "100%";
    container.style.overflow = "auto";
    const root = createRoot(container);
    root.render(<Sessions />);
    return { dispose: () => root.unmount() };
  },
});
