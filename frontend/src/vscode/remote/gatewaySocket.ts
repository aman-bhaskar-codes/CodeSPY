import { Emitter } from "@codingame/monaco-vscode-api/vscode/vs/base/common/event";
import type { IWorkbenchConstructionOptions } from "@codingame/monaco-vscode-api";

type IWebSocketFactory = NonNullable<
  IWorkbenchConstructionOptions["webSocketFactory"]
>;
type IWebSocket = ReturnType<IWebSocketFactory["create"]>;

/** The placeholder the workbench holds instead of the server's token: the gateway puts the real one in. */
export const PLACEHOLDER_TOKEN = "via-gateway";

/**
 * The workbench opens its server connection at `ws://<authority>/<quality>-<commit>/?...`. CodeSPY has no
 * server at that address: the connection goes to the session gateway on this site, which finds the session's
 * server, adds the real token and forwards. So the address is rewritten to the gateway's path.
 */
export function gatewayUrl(
  url: string,
  sessionId: string,
  origin: string,
): string {
  const original = new URL(url);
  const target = new URL(origin);
  target.protocol = target.protocol === "https:" ? "wss:" : "ws:";
  target.pathname = `/api/v1/agent-sessions/${encodeURIComponent(sessionId)}/remote${original.pathname.endsWith("/") ? original.pathname : original.pathname + "/"}`;
  const query = new URLSearchParams(original.search);
  query.delete("tkn"); // the gateway adds its own
  target.search = query.toString();
  return target.toString();
}

export function gatewaySocketFactory(
  sessionId: string,
  origin: string = window.location.origin,
): IWebSocketFactory {
  return {
    create(url: string): IWebSocket {
      const socket = new WebSocket(gatewayUrl(url, sessionId, origin));
      socket.binaryType = "arraybuffer";
      const data = new Emitter<ArrayBuffer>();
      const open = new Emitter<void>();
      const close = new Emitter<{
        code: number;
        reason: string;
        wasClean: boolean;
        event: unknown | undefined;
      } | void>();
      const error = new Emitter<unknown>();
      socket.addEventListener("open", () => open.fire());
      socket.addEventListener("message", (event) => {
        const payload = event.data;
        data.fire(
          typeof payload === "string"
            ? (new TextEncoder().encode(payload).buffer as ArrayBuffer)
            : (payload as ArrayBuffer),
        );
      });
      socket.addEventListener("close", (event) =>
        close.fire({
          code: event.code,
          reason: event.reason,
          wasClean: event.wasClean,
          event,
        }),
      );
      socket.addEventListener("error", (event) => error.fire(event));
      return {
        onData: data.event,
        onOpen: open.event,
        onClose: close.event,
        onError: error.event,
        send(payload: ArrayBuffer | ArrayBufferView<ArrayBuffer>) {
          socket.send(payload);
        },
        close() {
          socket.close();
        },
      };
    },
  };
}
