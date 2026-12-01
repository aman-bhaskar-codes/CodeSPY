import { useAgentWorkbench } from "./features/agent/useAgentWorkbench";
import { SessionBoundary } from "./workspace/SessionBoundary";
import { SearchPanel } from "./features/search/SearchPanel";
import { useQueryClient } from "@tanstack/react-query";
import { resolveFileByPath } from "./features/explorer/resolveFile";
import { QuickOpen } from "./features/explorer/QuickOpen";
import { SymbolPicker } from "./features/source/SymbolPicker";
import { useOpenFiles } from "./features/source/useOpenFiles";
import { FileTree } from "./features/explorer/FileTree";
import { WorkspaceHeading, WorkspaceShell } from "./workspace/WorkspaceShell";
import {
  PaneRegistry,
  workspaceDestinations,
} from "./workspace/panes/registry";
import { SessionNotices } from "./workspace/panes/SessionNotices";
import { useWorkspaceController } from "./workspace/useWorkspaceController";
import { WorkspaceContext } from "./workspace/workspaceContext";

export default function App() {
  return (
    <SessionBoundary>
      <WorkspaceApp />
    </SessionBoundary>
  );
}

function WorkspaceApp() {
  const ws = useWorkspaceController();
  const { session, logout, repositoryItems, snapshot } = ws;
  const { repository } = ws.selection;
  const queryClient = useQueryClient();
  const openFileAt = useOpenFiles((s) => s.open);
  const agent = useAgentWorkbench(session.data?.csrf_token, {
    repositoryId: repository || undefined,
    snapshotId: snapshot,
    openSource:
      repository && snapshot
        ? (path, line) => {
            void resolveFileByPath(queryClient, repository, snapshot, path)
              .then((file) => {
                if (!file) return;
                openFileAt(file, line);
                window.location.assign("#source-title");
              })
              .catch(() => undefined);
          }
        : undefined,
  });
  const fileOpen = useOpenFiles((s) => s.activeId !== null);
  const toggleSplit = useOpenFiles((s) => s.toggleSplit);
  const pickable = !!(session.data && snapshot && repository);
  return (
    <WorkspaceContext value={ws}>
      {agent?.connector}
      <WorkspaceShell
        onSignOut={session.data ? () => logout.mutate() : undefined}
        signingOut={logout.isPending}
        sessionState={
          session.isPending
            ? "checking"
            : session.data
              ? "available"
              : "unavailable"
        }
        repositoryLabel={
          repositoryItems.find((item) => item.id === repository)?.display_name
        }
        snapshotId={snapshot}
        explorer={
          session.data && snapshot && repository ? (
            <FileTree repositoryId={repository} snapshotId={snapshot} />
          ) : undefined
        }
        fileOpen={fileOpen}
        search={
          pickable && session.data ? (
            <SearchPanel
              repositoryId={repository}
              snapshotId={snapshot!}
              csrf={session.data.csrf_token}
            />
          ) : undefined
        }
        onSplitEditor={toggleSplit}
        renderPicker={
          pickable
            ? (kind, onClose) =>
                kind === "file" ? (
                  <QuickOpen
                    open
                    repositoryId={repository}
                    snapshotId={snapshot!}
                    onClose={onClose}
                  />
                ) : (
                  <SymbolPicker
                    open
                    repositoryId={repository}
                    snapshotId={snapshot!}
                    onClose={onClose}
                  />
                )
            : undefined
        }
        destinations={workspaceDestinations(ws)}
        agent={agent}
      >
        <WorkspaceHeading />
        <SessionNotices />
        {session.data && <PaneRegistry />}
      </WorkspaceShell>
    </WorkspaceContext>
  );
}
