import "vscode/localExtensionHost";
import "@codingame/monaco-vscode-theme-defaults-default-extension";
import "@codingame/monaco-vscode-python-default-extension";
import "@codingame/monaco-vscode-typescript-basics-default-extension";
import "@codingame/monaco-vscode-javascript-default-extension";
import "@codingame/monaco-vscode-json-default-extension";
import "@codingame/monaco-vscode-markdown-basics-default-extension";
import "@codingame/monaco-vscode-search-result-default-extension";
import { initialize, LogLevel } from "@codingame/monaco-vscode-api";
import { initUserConfiguration } from "@codingame/monaco-vscode-configuration-service-override/common";
import { initUserKeybindings } from "@codingame/monaco-vscode-keybindings-service-override";
import { createIndexedDBProviders } from "@codingame/monaco-vscode-files-service-override";
import * as vscode from "vscode";
import "./views/agentView";
import { registerAgentParticipant } from "./agent/chatParticipant";
import "./editors/reportEditor";
import { registerCore } from "./extension";
import { productConfiguration } from "./product";
import { registerFixtureFileSystems, WORKSPACE_FILE, WORKSPACE_SCHEME } from "./providers/memoryFs";
import { buildServices } from "./services";
import { Worker } from "./fakeWorker";

const started = performance.now();

await createIndexedDBProviders(); // where user settings and keybindings live (VSC-2 moves them server-side)
await registerFixtureFileSystems();

const workers: Partial<Record<string, Worker>> = {
  editorWorkerService: new Worker(
    new URL("monaco-editor/esm/vs/editor/editor.worker.js", import.meta.url),
    { type: "module" },
  ),
  TextMateWorker: new Worker(
    new URL("@codingame/monaco-vscode-textmate-service-override/worker", import.meta.url),
    { type: "module" },
  ),
  OutputLinkDetectionWorker: new Worker(
    new URL("@codingame/monaco-vscode-output-service-override/worker", import.meta.url),
    { type: "module" },
  ),
  LocalFileSearchWorker: new Worker(
    new URL("@codingame/monaco-vscode-search-service-override/worker", import.meta.url),
    { type: "module" },
  ),
};
// The worker lookup hooks are part of the editor API but missing from its declared type.
window.MonacoEnvironment = {
  getWorkerUrl(_id: string, label: string) {
    return workers[label]?.url.toString() ?? "";
  },
  getWorkerOptions(_id: string, label: string) {
    return workers[label]?.options;
  },
} as typeof window.MonacoEnvironment;

await Promise.all([initUserConfiguration("{}"), initUserKeybindings("[]")]);

const container = document.createElement("div");
container.id = "codespy-workbench";
container.style.height = "100vh";
document.body.replaceChildren(container);

await initialize(
  buildServices(),
  container,
  {
    enableWorkspaceTrust: true,
    developmentOptions: { logLevel: LogLevel.Warning },
    productConfiguration,
    configurationDefaults: {
      "window.title": "CodeSPY${separator}${dirty}${activeEditorShort}",
      "workbench.startupEditor": "none",
      "telemetry.telemetryLevel": "off",
      "workbench.colorTheme": "CodeSPY Dark",
      "workbench.productIconTheme": "codespy-icons",
      "update.mode": "none",
      "extensions.autoCheckUpdates": false,
      "files.hotExit": "off",
      "workbench.localHistory.enabled": false,
      "workbench.activity.showAccounts": false,
      "terminal.integrated.gpuAcceleration": "off",
      "files.exclude": { "**/.codespy": true },
    },
    workspaceProvider: {
      trusted: true,
      async open() {
        return true;
      },
      workspace: {
        workspaceUri: vscode.Uri.from({ scheme: WORKSPACE_SCHEME, path: WORKSPACE_FILE }),
      },
    },
  },
  { userHome: vscode.Uri.file("/") },
);

registerAgentParticipant();
const core = registerCore();
await core.getApi();
(window as unknown as { __workbenchReadyMs: number }).__workbenchReadyMs =
  performance.now() - started;
document.documentElement.dataset.workbench = "ready";
