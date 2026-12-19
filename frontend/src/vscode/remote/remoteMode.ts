import type { IWorkbenchConstructionOptions } from "@codingame/monaco-vscode-api";
import { getServerProductSegment } from "@codingame/monaco-vscode-api/vscode/vs/base/common/network";
import { URI } from "@codingame/monaco-vscode-api/vscode/vs/base/common/uri";
import product from "@codingame/monaco-vscode-api/vscode/vs/platform/product/common/product";
import { gatewaySocketFactory, PLACEHOLDER_TOKEN } from "./gatewaySocket";
import { portsProvider, previewResolver } from "./previewLinks";

export type RemoteState = "ready" | "unavailable" | "starting";

/** The workbench's folder in the session's dev container (the container mounts the workspace there). */
export const REMOTE_FOLDER = "/workspace";
/** A label the workbench shows for the server; the connection really goes through the session gateway. */
export const REMOTE_AUTHORITY = "codespy-dev";

/**
 * Whether the session has a dev environment. Asking may start the server, so it can take a while: no answer in
 * `timeoutMs` is "starting" (the workbench keeps the built-in providers and offers a retry); any error or an
 * answer that is not "ready" is "unavailable" (plan DE-2 fallback).
 */
export async function fetchRemoteState(
  sessionId: string,
  fetcher: typeof fetch = fetch,
  timeoutMs = 30_000,
): Promise<RemoteState> {
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  try {
    const response = await fetcher(
      `/api/v1/agent-sessions/${encodeURIComponent(sessionId)}/remote-status`,
      { credentials: "same-origin", signal: controller.signal },
    );
    if (!response.ok) return "unavailable";
    const body = (await response.json()) as { state?: unknown };
    return body.state === "ready" ? "ready" : "unavailable";
  } catch {
    return timedOut ? "starting" : "unavailable";
  } finally {
    clearTimeout(timer);
  }
}

/** The remote workspace folder as the workbench opens it. */
export const REMOTE_FOLDER_URI = `vscode-remote://${REMOTE_AUTHORITY}${REMOTE_FOLDER}`;

/** What the workbench is constructed with to use the session's dev container through the gateway. */
export function remoteOptions(
  sessionId: string,
  origin?: string,
): Pick<
  IWorkbenchConstructionOptions,
  | "remoteAuthority"
  | "connectionToken"
  | "webSocketFactory"
  | "resourceUriProvider"
  | "resolveExternalUri"
  | "tunnelProvider"
> {
  return {
    // A forwarded port opens on the preview origin through a one-time link (DE-8), not on this origin.
    resolveExternalUri: previewResolver(sessionId, origin),
    tunnelProvider: portsProvider(),
    remoteAuthority: REMOTE_AUTHORITY,
    connectionToken: PLACEHOLDER_TOKEN,
    webSocketFactory: gatewaySocketFactory(sessionId, origin),
    resourceUriProvider(uri) {
      if (uri.scheme !== "vscode-remote" || uri.authority !== REMOTE_AUTHORITY)
        return uri;
      const target = new URL(origin ?? window.location.origin);
      return URI.from({
        scheme: target.protocol.slice(0, -1),
        authority: target.host,
        path: `/api/v1/agent-sessions/${encodeURIComponent(sessionId)}/remote/${getServerProductSegment(product)}/vscode-remote-resource`,
        query: `path=${encodeURIComponent(uri.path)}`,
      });
    },
  };
}
