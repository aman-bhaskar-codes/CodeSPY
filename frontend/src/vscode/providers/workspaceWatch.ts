import { openAgentStream } from "../../features/agent/state/sseClient";
import type { RevisionSubscribe } from "./workspaceFs";

/**
 * Subscribes to a session's `workspace.revision` events (the agent's edits and any tab's saves) and hands each
 * revision's changed paths to the provider. It starts after the session's newest event so a long history is not
 * replayed, and the SSE client resumes by sequence after a dropped connection.
 */
export function watchWorkspaceRevisions(
  sessionId: string,
  fetchImpl: typeof fetch = fetch.bind(globalThis),
): RevisionSubscribe {
  return (onChanged) => {
    let last = 0;
    let closed = false;
    let handle: { close: () => void } | null = null;
    void (async () => {
      try {
        const response = await fetchImpl(
          `/api/v1/agent-sessions/${encodeURIComponent(sessionId)}`,
          { credentials: "same-origin" },
        );
        if (response.ok)
          last =
            ((await response.json()) as { last_seq?: number }).last_seq ?? 0;
      } catch {
        /* start from the beginning of what the stream offers */
      }
      if (closed) return;
      handle = openAgentStream({
        url: (after) =>
          `/api/v1/agent-sessions/${encodeURIComponent(sessionId)}/stream?after=${after}`,
        after: () => last,
        onEvent: (event) => {
          last = Math.max(last, event.seq);
          if (event.type === "workspace.revision") {
            const paths =
              (event.payload as { changed_paths?: string[] }).changed_paths ??
              [];
            if (paths.length) onChanged(paths);
          }
        },
      });
    })();
    return () => {
      closed = true;
      handle?.close();
    };
  };
}
