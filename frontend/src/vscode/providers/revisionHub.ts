import type { RevisionSubscribe } from "./workspaceFs";

/**
 * One subscription to the session's revision events shared by everyone who wants them (the file system watcher, Source Control).
 * The underlying stream opens with the first listener and closes with the last.
 */
export function createRevisionHub(
  source: RevisionSubscribe,
): RevisionSubscribe {
  const listeners = new Set<(paths: readonly string[]) => void>();
  let stop: (() => void) | null = null;
  return (onChanged) => {
    listeners.add(onChanged);
    if (!stop)
      stop = source((paths) => [...listeners].forEach((l) => l(paths)));
    return () => {
      listeners.delete(onChanged);
      if (listeners.size === 0 && stop) {
        stop();
        stop = null;
      }
    };
  };
}
