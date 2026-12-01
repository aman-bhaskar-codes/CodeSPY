import { Emitter } from "@codingame/monaco-vscode-api/vscode/vs/base/common/event";
import { URI } from "@codingame/monaco-vscode-api/vscode/vs/base/common/uri";
import type { IWorkbenchConstructionOptions } from "@codingame/monaco-vscode-api";

type TunnelProvider = NonNullable<
  IWorkbenchConstructionOptions["tunnelProvider"]
>;

/** Hosts a dev server's forwarded port can show up under (the Ports view uses these). */
const LOOPBACK = new Set(["localhost", "127.0.0.1", "0.0.0.0", "[::1]"]);

/** The port of a loopback http(s) address, or null when the address is not one of the person's dev servers. */
export function forwardedPort(uri: URI): number | null {
  if (uri.scheme !== "http" && uri.scheme !== "https") return null;
  const [host, port] = uri.authority.split(":");
  if (!LOOPBACK.has(host.toLowerCase()) || !port) return null;
  const number = Number(port);
  return Number.isInteger(number) && number >= 1024 && number <= 65535
    ? number
    : null;
}

/**
 * Opens a forwarded port on the preview origin. The workbench resolves `http://localhost:3000/...` for display as well as for opening, so
 * the address it gets must be stable and must not hold a credential: it points at this site's "open" route, which makes the one-time link
 * when the person follows it. Anything that is not a loopback port is left as it is.
 */
export function previewResolver(
  sessionId: string,
  origin: string = window.location.origin,
) {
  return async (uri: URI): Promise<URI> => {
    const port = forwardedPort(uri);
    if (port === null) return uri;
    // The landing page rides in the path and query, not in a parameter: the editor may re-encode a query it displays.
    const landing = uri.path && uri.path !== "/" ? uri.path : "";
    const open = new URL(
      `/api/v1/agent-sessions/${encodeURIComponent(sessionId)}/ports/${port}/open${landing}`,
      origin,
    );
    open.search = uri.query ? `?${uri.query}` : "";
    return URI.parse(open.toString());
  };
}

/**
 * Turns on the Ports view for a dev environment. The workbench lists the ports the server finds listening in the container; "forwarding"
 * one needs no tunnel here (the preview server reaches it on demand), so a forwarded port is just a local-looking address that the resolver
 * above swaps for a one-time preview link when it is opened. Ports below 1024 are not offered. Every port is private.
 */
export function portsProvider(): TunnelProvider {
  return {
    features: {
      elevation: false,
      public: false,
      privacyOptions: [],
      protocol: false,
    },
    showPortCandidate: async (_host, port) => port >= 1024 && port <= 65535,
    tunnelFactory: (options) => {
      const disposed = new Emitter<void>();
      return Promise.resolve({
        remoteAddress: options.remoteAddress,
        localAddress: `localhost:${options.remoteAddress.port}`,
        privacy: "private",
        protocol: "http",
        onDidDispose: disposed.event,
        dispose: () => disposed.fire(),
      });
    },
  };
}
