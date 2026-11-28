import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../../api/client";
import type { AgentCommands, WorkspaceFile } from "../commands";
import { describeProblem } from "../errors";
import type { AgentViewModel } from "../state/viewModel";

export interface Conflict {
  /** The file as it is on the server now. */
  theirs: WorkspaceFile;
  /** Who made the change that got in the way. */
  author: "agent" | "user" | "unknown";
}

export interface FileBuffer {
  path: string;
  /** What the server held when this edit started (or was last saved). */
  base: WorkspaceFile | null;
  /** The text in the editor. */
  text: string;
  dirty: boolean;
  phase: "loading" | "ready" | "saving" | "conflict" | "failed";
  problem: string | null;
  conflict: Conflict | null;
  /** The agent changed the file while there were unsaved edits (revision), awaiting a choice. */
  agentChange: number | null;
  /** A note about what just happened ("Saved", "Reloaded because the agent changed it"). */
  note: string | null;
  setText: (text: string) => void;
  save: () => Promise<void>;
  /** Replace the editor's text with the server's, dropping unsaved edits. */
  reload: () => Promise<void>;
  /** Open the three-way view against what the server holds now. */
  compare: () => Promise<void>;
  /** Save over what is on the server, on top of the version just seen in the conflict. */
  keepMine: () => Promise<void>;
  takeTheirs: () => void;
}

function authorOf(error: ApiError): Conflict["author"] {
  const value = error.body.author_of_actual;
  return value === "agent" || value === "user" ? value : "unknown";
}

/**
 * One file open for editing: loads it, tracks the edit against the hash it started from, saves with that
 * hash, and handles the two ways it can go stale: a save the server refuses, and the agent changing the
 * file while it is open (a clean buffer follows silently; a dirty one is left alone and flagged).
 */
export function useFileBuffer(
  commands: AgentCommands,
  sessionId: string,
  path: string,
  view: AgentViewModel | undefined,
): FileBuffer {
  const [base, setBase] = useState<WorkspaceFile | null>(null);
  const [text, setTextState] = useState("");
  const [phase, setPhase] = useState<FileBuffer["phase"]>("loading");
  const [problem, setProblem] = useState<string | null>(null);
  const [conflict, setConflict] = useState<Conflict | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const baseRef = useRef<WorkspaceFile | null>(null);
  const textRef = useRef("");
  useEffect(() => {
    baseRef.current = base;
    textRef.current = text;
  }, [base, text]);
  const dirty = base !== null && text !== base.content;

  const adopt = useCallback((file: WorkspaceFile, message: string | null) => {
    setBase(file);
    setTextState(file.content);
    setConflict(null);
    setProblem(null);
    setPhase("ready");
    setNote(message);
  }, []);

  useEffect(() => {
    let current = true; // the dialog mounts a fresh editor per file, so the state starts as loading
    commands
      .readFile(sessionId, path)
      .then((file) => current && adopt(file, null))
      .catch((error) => {
        if (!current) return;
        setProblem(describeProblem(error).message);
        setPhase("failed");
      });
    return () => {
      current = false;
    };
  }, [commands, sessionId, path, adopt]);

  // The agent changed this file while it was open.
  const lastAgentRevision = view?.revisions
    .filter((r) => r.author === "agent" && r.changedPaths.includes(path))
    .reduce((top, r) => Math.max(top, r.revision), 0);
  const newerAgentRevision =
    base !== null &&
    lastAgentRevision !== undefined &&
    lastAgentRevision > base.revision
      ? lastAgentRevision
      : null;
  // With unsaved edits the buffer is left alone and the person is told; a clean one follows the agent.
  const agentChange = dirty ? newerAgentRevision : null;
  useEffect(() => {
    if (
      newerAgentRevision === null ||
      textRef.current !== baseRef.current?.content
    )
      return;
    let current = true;
    commands
      .readFile(sessionId, path)
      .then(
        (file) =>
          current &&
          adopt(
            file,
            `Reloaded: the agent changed this file (revision ${newerAgentRevision}).`,
          ),
      )
      .catch(() => undefined);
    return () => {
      current = false;
    };
  }, [newerAgentRevision, commands, sessionId, path, adopt]);

  const setText = useCallback((next: string) => {
    setTextState(next);
    setNote(null);
  }, []);

  const attempt = useCallback(
    async (baseHash: string | null) => {
      setPhase("saving");
      setProblem(null);
      try {
        const saved = await commands.writeFile(sessionId, {
          path,
          content: textRef.current,
          base_hash: baseHash,
        });
        const file: WorkspaceFile = {
          path,
          content: textRef.current,
          sha256: saved.sha256,
          size: new TextEncoder().encode(textRef.current).length,
          revision: saved.revision,
        };
        setBase(file);
        setConflict(null);
        setPhase("ready");
        setNote(`Saved (workspace revision ${saved.revision}).`);
      } catch (error) {
        if (error instanceof ApiError && error.code === "workspace_conflict") {
          try {
            const theirs = await commands.readFile(sessionId, path);
            setConflict({ theirs, author: authorOf(error) });
            setPhase("conflict");
            return;
          } catch (inner) {
            setProblem(describeProblem(inner).message);
          }
        } else {
          setProblem(describeProblem(error).message);
        }
        setPhase("ready");
      }
    },
    [commands, sessionId, path],
  );

  const save = useCallback(async () => {
    // Nothing to save is not a save: no request, no "Saved" note, no new revision.
    if (baseRef.current && textRef.current === baseRef.current.content) return;
    await attempt(baseRef.current?.sha256 ?? null);
  }, [attempt]);

  const reload = useCallback(async () => {
    try {
      adopt(
        await commands.readFile(sessionId, path),
        "Reloaded from the workspace.",
      );
    } catch (error) {
      setProblem(describeProblem(error).message);
    }
  }, [commands, sessionId, path, adopt]);

  const compare = useCallback(async () => {
    try {
      const theirs = await commands.readFile(sessionId, path);
      setConflict({ theirs, author: "agent" });
      setPhase("conflict");
    } catch (error) {
      setProblem(describeProblem(error).message);
    }
  }, [commands, sessionId, path]);

  const keepMine = useCallback(async () => {
    if (conflict) await attempt(conflict.theirs.sha256);
  }, [conflict, attempt]);

  const takeTheirs = useCallback(() => {
    if (conflict) adopt(conflict.theirs, "Took the workspace's version.");
  }, [conflict, adopt]);

  return {
    path,
    base,
    text,
    dirty,
    phase,
    problem,
    conflict,
    agentChange,
    note,
    setText,
    save,
    reload,
    compare,
    keepMine,
    takeTheirs,
  };
}
