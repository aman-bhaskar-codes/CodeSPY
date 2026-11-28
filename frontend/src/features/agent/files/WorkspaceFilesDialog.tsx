import { useMemo, useState } from "react";
import { Button } from "../../../ui/Button";
import { InlineNotice } from "../../../ui/InlineNotice";
import { Modal } from "../../../ui/Modal";
import type { AgentCommands } from "../commands";
import { describeProblem } from "../errors";
import type { AgentViewModel } from "../state/viewModel";
import { FileEditor } from "./FileEditor";
import { useFileBuffer } from "./useFileBuffer";
import styles from "./Files.module.css";

/** Paths the session has changed, most recently changed first, each once. */
export function changedPaths(view: AgentViewModel | undefined): string[] {
  const paths: string[] = [];
  for (const revision of [...(view?.revisions ?? [])].reverse())
    for (const path of revision.changedPaths)
      if (!paths.includes(path)) paths.push(path);
  return paths;
}

interface Props {
  open: boolean;
  onClose: () => void;
  sessionId: string;
  view: AgentViewModel | undefined;
  commands: AgentCommands;
}

/** The workspace's files: the ones the session changed, any other by path, and the editor for one. */
export function WorkspaceFilesDialog({
  open,
  onClose,
  sessionId,
  view,
  commands,
}: Props) {
  const [path, setPath] = useState<string | null>(null);
  return (
    <Modal
      open={open}
      title={path ? `Edit ${path}` : "Workspace files"}
      description={
        path
          ? "Your edits are saved to the session's workspace, not to the repository."
          : "Open a file from the session's workspace to edit it."
      }
      onClose={() => {
        setPath(null);
        onClose();
      }}
    >
      {path ? (
        <Editing
          key={path}
          path={path}
          sessionId={sessionId}
          view={view}
          commands={commands}
          onBack={() => setPath(null)}
          onClose={() => {
            setPath(null);
            onClose();
          }}
        />
      ) : (
        <FileList view={view} onOpen={setPath} />
      )}
    </Modal>
  );
}

function FileList({
  view,
  onOpen,
}: {
  view: AgentViewModel | undefined;
  onOpen: (path: string) => void;
}) {
  const changed = useMemo(() => changedPaths(view), [view]);
  const [typed, setTyped] = useState("");
  return (
    <div className={styles.list}>
      <h3>Changed in this session</h3>
      {changed.length === 0 ? (
        <p className={styles.muted}>No files have been changed yet.</p>
      ) : (
        <ul aria-label="Files changed in this session">
          {changed.map((path) => (
            <li key={path}>
              <code>{path}</code>{" "}
              <Button aria-label={`Edit ${path}`} onClick={() => onOpen(path)}>
                Edit
              </Button>
            </li>
          ))}
        </ul>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (typed.trim()) onOpen(typed.trim());
        }}
      >
        <label>
          Open a file by path{" "}
          <input
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            placeholder="backend/app/auth.py"
          />
        </label>{" "}
        <Button type="submit" disabled={!typed.trim()}>
          Open
        </Button>
      </form>
    </div>
  );
}

function Editing({
  path,
  sessionId,
  view,
  commands,
  onBack,
  onClose,
}: {
  path: string;
  sessionId: string;
  view: AgentViewModel | undefined;
  commands: AgentCommands;
  onBack: () => void;
  onClose: () => void;
}) {
  const buffer = useFileBuffer(commands, sessionId, path, view);
  const [asked, setAsked] = useState(false);
  const [askProblem, setAskProblem] = useState<string | null>(null);
  const [leaving, setLeaving] = useState<"back" | "close" | null>(null);
  const idle = view?.status === "idle" || view?.status === "interrupted";

  async function askAgent() {
    setAskProblem(null);
    try {
      await commands.sendMessage(
        sessionId,
        `I changed ${path} while you were working on it. Please read my version of the file first and carry on from it: rebase your edits onto my version and do not overwrite my changes.`,
      );
      setAsked(true);
    } catch (error) {
      setAskProblem(describeProblem(error).message);
    }
  }

  function leave(where: "back" | "close") {
    if (buffer.dirty) setLeaving(where);
    else if (where === "back") onBack();
    else onClose();
  }

  return (
    <div>
      <FileEditor
        buffer={buffer}
        canAskAgent={idle}
        onAskAgent={askAgent}
        asked={asked}
      />
      {askProblem && <InlineNotice tone="danger">{askProblem}</InlineNotice>}
      {leaving ? (
        <InlineNotice tone="danger">
          You have unsaved changes to {path}.{" "}
          <Button
            intent="danger"
            onClick={() => (leaving === "back" ? onBack() : onClose())}
          >
            Discard changes
          </Button>{" "}
          <Button onClick={() => setLeaving(null)}>Keep editing</Button>
        </InlineNotice>
      ) : (
        <div className={styles.actions}>
          <Button onClick={() => leave("back")}>Back to files</Button>
          <Button onClick={() => leave("close")}>Close</Button>
        </div>
      )}
    </div>
  );
}
