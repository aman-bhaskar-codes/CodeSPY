import {
  registerCustomView,
  ViewContainerLocation,
} from "@codingame/monaco-vscode-workbench-service-override";
import { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  listAgentSessions,
  type SessionSummary,
} from "../../features/agent/commands";
import { workbenchUrl } from "../open/openFolder";
import sessionsIcon from "../theme/sessions.svg?url";
import "../../styles/tokens.css";
import "../theme/bridge.css";
import { toRows, type SessionRow } from "./sessionRows";

const REFRESH_MS = 10_000;

const BADGE_COLOUR: Record<SessionRow["badge"], string> = {
  "needs approval": "var(--cs-warning)",
  running: "var(--cs-action)",
  idle: "var(--cs-muted)",
  stopped: "var(--cs-muted)",
  failed: "var(--cs-danger)",
};

/** Every session the person has, as a list; choosing one reloads the workbench onto it. */
function Sessions() {
  const [items, setItems] = useState<SessionSummary[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [loadedAt, setLoadedAt] = useState(0);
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
    return () => window.clearInterval(timer);
  }, [load]);

  const current = new URLSearchParams(window.location.search).get("session");
  const rows = items ? toRows(items, loadedAt) : [];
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
      <ul role="list" style={{ listStyle: "none", margin: 0, padding: 0 }}>
        {rows.map((row) => (
          <li key={row.id}>
            <button
              type="button"
              disabled={!row.target}
              aria-current={row.id === current ? "true" : undefined}
              onClick={() => {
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
              }}
              style={{
                display: "block",
                width: "100%",
                textAlign: "left",
                padding: "6px 12px",
                background:
                  row.id === current
                    ? "var(--vscode-list-inactiveSelectionBackground, transparent)"
                    : "transparent",
                border: 0,
                color: "inherit",
                font: "inherit",
                cursor: row.target ? "pointer" : "default",
              }}
            >
              <span
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  gap: 8,
                }}
              >
                <span
                  style={{
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                  }}
                >
                  {row.title}
                </span>
                <span
                  style={{
                    color: BADGE_COLOUR[row.badge],
                    whiteSpace: "nowrap",
                  }}
                >
                  {row.badge}
                </span>
              </span>
              <span style={{ color: "var(--cs-muted)" }}>{row.detail}</span>
            </button>
          </li>
        ))}
      </ul>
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
