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
import "./editors/reportEditor";
import { registerCore } from "./extension";
import { workbenchOptions } from "./workbenchConfig";
import {
  registerFixtureFileSystems,
  WORKSPACE_FILE,
  WORKSPACE_SCHEME,
} from "./providers/memoryFs";
import { registerSessionFileSystems } from "./providers/realFs";
import { sessionFromLocation } from "./providers/sessionLocation";
import { api } from "../api/client";
import { registerOpenFolderCommands } from "./open/commands";
import { buildServices } from "./services";
import { Worker } from "./fakeWorker";

/** Starts the workbench once; later calls return the same container, so a remount only moves it. */
export interface Booted {
  element: HTMLElement;
  ready: Promise<void>;
}

let booted: Booted | null = null;

export function bootWorkbench(options: { chat?: boolean } = {}): Booted {
  if (booted) return booted;
  const element = document.createElement("div");
  element.id = "codespy-workbench";
  element.style.height = "100vh";
  booted = { element, ready: start(element, options) };
  return booted;
}

async function start(container: HTMLElement, options: { chat?: boolean }) {
  const started = performance.now();
  const chat = options.chat ? await import("./chatStack") : null;
  await createIndexedDBProviders(); // where user settings and keybindings live (VSC-2 moves them server-side)
  // A session named in the address opens the real workspace and snapshot; otherwise the fixture (tests, spikes).
  const named = sessionFromLocation(window.location.search);
  let afterInitialize: () => Promise<void> = async () => {};
  let workspaceUri: vscode.Uri = vscode.Uri.from({
    scheme: WORKSPACE_SCHEME,
    path: WORKSPACE_FILE,
  });
  if (named) {
    const [session, repositories] = await Promise.all([
      api.session(),
      api.repositories(),
    ]);
    const repositoryName =
      repositories.items.find((r) => r.id === named.repositoryId)
        ?.display_name ?? "Repository";
    const registered = await registerSessionFileSystems({
      ...named,
      repositoryName,
      csrf: () => session.csrf_token,
    });
    workspaceUri = registered.workspaceUri as unknown as vscode.Uri;
    afterInitialize = registered.afterInitialize;
  } else {
    await registerFixtureFileSystems();
  }

  const workers: Partial<Record<string, Worker>> = {
    editorWorkerService: new Worker(
      new URL("monaco-editor/esm/vs/editor/editor.worker.js", import.meta.url),
      { type: "module" },
    ),
    TextMateWorker: new Worker(
      new URL(
        "@codingame/monaco-vscode-textmate-service-override/worker",
        import.meta.url,
      ),
      { type: "module" },
    ),
    OutputLinkDetectionWorker: new Worker(
      new URL(
        "@codingame/monaco-vscode-output-service-override/worker",
        import.meta.url,
      ),
      { type: "module" },
    ),
    LocalFileSearchWorker: new Worker(
      new URL(
        "@codingame/monaco-vscode-search-service-override/worker",
        import.meta.url,
      ),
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

  while (!container.isConnected)
    await new Promise((r) => requestAnimationFrame(r));
  await initialize(
    buildServices(chat ? chat.chatServices() : {}),
    container,
    workbenchOptions({ workspaceUri }, LogLevel.Warning),
    { userHome: vscode.Uri.file("/") },
  );

  await afterInitialize();
  chat?.registerAgentParticipant();
  const core = registerCore();
  await core.getApi();
  registerOpenFolderCommands();
  (window as unknown as { __workbenchReadyMs: number }).__workbenchReadyMs =
    performance.now() - started;
  document.documentElement.dataset.workbench = "ready";
}
