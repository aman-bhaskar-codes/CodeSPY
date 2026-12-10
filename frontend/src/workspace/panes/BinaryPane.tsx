import { BinaryWorkbench } from "../../features/binary/BinaryWorkbench";
import { useActiveView } from "../WorkspaceShell";
import { useWorkspace } from "../workspaceContext";
import type { SnapshotPaneProps } from "./types";

export function BinaryPane({ repository, snapshot }: SnapshotPaneProps) {
  const { session } = useWorkspace();
  const active = useActiveView();
  // Nothing is requested until the person opens this view.
  if (active !== "binary-title") return null;
  return (
    <section aria-labelledby="binary-title">
      <h2 id="binary-title" tabIndex={-1}>
        Binary analysis
      </h2>
      <BinaryWorkbench
        repositoryId={repository}
        snapshotId={snapshot}
        csrfToken={session.data?.csrf_token ?? ""}
      />
    </section>
  );
}
