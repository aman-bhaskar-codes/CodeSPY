import type { IWorkbenchConstructionOptions } from "@codingame/monaco-vscode-api";
import { gatewaySocketFactory, PLACEHOLDER_TOKEN } from "./gatewaySocket";

export type RemoteState = "ready" | "unavailable";

/** The workbench's folder in the session's dev container (the container mounts the workspace there). */
export const REMOTE_FOLDER = "/workspace";
/** A label the workbench shows for the server; the connection really goes through the session gateway. */
export const REMOTE_AUTHORITY = "codespy-dev";

/**
 * Whether the session has a dev environment. Asking may start the server, so it can take a while: no answer in
 * `timeoutMs` counts as unavailable and the workbench keeps the built-in providers (plan DE-2 fallback).
 */
export async function fetchRemoteState(
  sessionId: string,
  fetcher: typeof fetch = fetch,
  timeoutMs = 30_000,
): Promise<RemoteState> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetcher(
      `/api/v1/agent-sessions/${encodeURIComponent(sessionId)}/remote-status`,
      { credentials: "same-origin", signal: controller.signal },
    );
    if (!response.ok) return "unavailable";
    const body = (await response.json()) as { state?: unknown };
    return body.state === "ready" ? "ready" : "unavailable";
  } catch {
    return "unavailable";
  } finally {
    clearTimeout(timer);
  }
}

/** What the workbench is constructed with to use the session's dev container through the gateway. */
export function remoteOptions(
  sessionId: string,
  origin?: string,
): Pick<
  IWorkbenchConstructionOptions,
  "remoteAuthority" | "connectionToken" | "webSocketFactory"
> {
  return {
    remoteAuthority: REMOTE_AUTHORITY,
    connectionToken: PLACEHOLDER_TOKEN,
    webSocketFactory: gatewaySocketFactory(sessionId, origin),
  };
}
