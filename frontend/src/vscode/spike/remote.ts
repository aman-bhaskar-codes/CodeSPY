// DE-0 spike only (not shipped): connects the workbench to a VS Code server (remote extension host) and opens a remote folder.
// Query: ?authority=127.0.0.1:18000&token=...&folder=/tmp&commit=<server commit, optional>
import "vscode/localExtensionHost";
import { initialize, LogLevel } from "@codingame/monaco-vscode-api";
import getRemoteAgentServiceOverride from "@codingame/monaco-vscode-remote-agent-service-override";
import getTerminalServiceOverride from "@codingame/monaco-vscode-terminal-service-override";
import * as vscode from "vscode";
import { buildServices } from "../services";
import { productConfiguration } from "../product";
import {
  gatewaySocketFactory,
  PLACEHOLDER_TOKEN,
} from "../remote/gatewaySocket";

const q = new URLSearchParams(window.location.search);
const authority = q.get("authority") ?? "127.0.0.1:18000";
const gateway = q.get("gateway"); // a session id: connect through the session gateway on this site
const token = gateway ? PLACEHOLDER_TOKEN : (q.get("token") ?? "");
const folder = q.get("folder") ?? "/tmp";
const commit = q.get("commit") ?? undefined;
const container = document.getElementById("workbench")!;
(window as unknown as { __spike: string }).__spike = "starting";

const workers = {} as Record<string, Worker>;
window.MonacoEnvironment = {
  getWorkerUrl: () => "",
} as typeof window.MonacoEnvironment;
void workers;

await initialize(
  {
    ...buildServices(),
    ...getTerminalServiceOverride(),
    ...getRemoteAgentServiceOverride({ scanRemoteExtensions: false }),
  },
  container,
  {
    remoteAuthority: authority,
    connectionToken: token,
    ...(gateway ? { webSocketFactory: gatewaySocketFactory(gateway) } : {}),
    developmentOptions: { logLevel: LogLevel.Debug },
    productConfiguration: {
      ...productConfiguration,
      ...(commit ? { commit } : {}),
    },
    workspaceProvider: {
      trusted: true,
      async open() {
        return true;
      },
      workspace: {
        folderUri: vscode.Uri.from({
          scheme: "vscode-remote",
          authority,
          path: folder,
        }),
      },
    },
  },
);
(window as unknown as { __spike: string }).__spike = "initialized";
