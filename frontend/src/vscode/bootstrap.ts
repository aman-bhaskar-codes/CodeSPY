import "vscode/localExtensionHost";
import "@codingame/monaco-vscode-theme-defaults-default-extension";
import "@codingame/monaco-vscode-python-default-extension";
import "@codingame/monaco-vscode-typescript-basics-default-extension";
import "@codingame/monaco-vscode-javascript-default-extension";
import "@codingame/monaco-vscode-json-default-extension";
import "@codingame/monaco-vscode-markdown-basics-default-extension";
import "@codingame/monaco-vscode-search-result-default-extension";
import "@codingame/monaco-vscode-go-default-extension";
import "@codingame/monaco-vscode-rust-default-extension";
import "@codingame/monaco-vscode-java-default-extension";
import "@codingame/monaco-vscode-cpp-default-extension";
import "@codingame/monaco-vscode-ruby-default-extension";
import "@codingame/monaco-vscode-php-default-extension";
import "@codingame/monaco-vscode-swift-default-extension";
import "@codingame/monaco-vscode-shellscript-default-extension";
import "@codingame/monaco-vscode-yaml-default-extension";
import "@codingame/monaco-vscode-html-default-extension";
import "@codingame/monaco-vscode-css-default-extension";
import "@codingame/monaco-vscode-xml-default-extension";
import "@codingame/monaco-vscode-sql-default-extension";
import "@codingame/monaco-vscode-docker-default-extension";
import "@codingame/monaco-vscode-make-default-extension";
import "@codingame/monaco-vscode-ini-default-extension";
import { initialize, LogLevel } from "@codingame/monaco-vscode-api";
import { initUserConfiguration } from "@codingame/monaco-vscode-configuration-service-override/common";
import { initUserKeybindings } from "@codingame/monaco-vscode-keybindings-service-override";
import { createIndexedDBProviders } from "@codingame/monaco-vscode-files-service-override";
import * as vscode from "vscode";
import "./views/agentView";
import "./views/sessionsView";
import "./views/agentPanels";
import { markServicesReady } from "./views/servicesReady";
import { startSessionConnector } from "./views/sessionConnector";
import "./editors/reportEditor";
import { registerCore } from "./extension";
import { workbenchOptions } from "./workbenchConfig";
import {
  registerFixtureFileSystems,
  WORKSPACE_FILE,
  WORKSPACE_SCHEME,
} from "./providers/memoryFs";
import { BASE_SCHEME, registerSessionFileSystems } from "./providers/realFs";
import { startAgentDiagnostics } from "./diagnostics/agentDiagnostics";
import { startSourceControl } from "./scm/sourceControl";
import { startAgentTerminals } from "./terminal/agentTerminals";
import { startCheckpointTimeline } from "./timeline/timelineProvider";
import { sessionFromLocation } from "./providers/sessionLocation";
import { api } from "../api/client";
import { registerOpenFolderCommands } from "./open/commands";
import { realPreferencesApi } from "./preferences/api";
import { startPreferenceSync } from "./preferences/wire";
import { initialContent, loadInitial } from "./preferences/sync";
import { buildServices } from "./services";
import {
  fetchRemoteState,
  REMOTE_FOLDER_URI,
  remoteOptions,
} from "./remote/remoteMode";
import { showDevEnvironmentItem } from "./remote/statusItem";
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
  let sessionFs: Awaited<ReturnType<typeof registerSessionFileSystems>> | null =
    null;
  let remoteState: Awaited<ReturnType<typeof fetchRemoteState>> | null = null;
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
    // A session with a dev environment opens its workspace in the container through the session gateway (DE-2);
    // otherwise (or if it is not ready in time) the built-in file systems and terminal serve, as before.
    remoteState = await fetchRemoteState(named.sessionId);
    const registered = await registerSessionFileSystems(
      {
        ...named,
        repositoryName,
        csrf: () => session.csrf_token,
      },
      remoteState === "ready" ? { workspaceFolderUri: REMOTE_FOLDER_URI } : {},
    );
    workspaceUri = registered.workspaceUri as unknown as vscode.Uri;
    afterInitialize = registered.afterInitialize;
    sessionFs = registered;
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

  // The person's settings and keybindings come from the server (VSC-10); unreachable, the browser starts empty and saves nothing.
  const preferences = await loadInitial(realPreferencesApi());
  // The server's copy wins once it has one. Before that (revision 0) the file already in this browser is kept, and the
  // first sync below saves it, so settings made before this existed are not lost.
  await Promise.all([
    initUserConfiguration(initialContent("settings", preferences.settings), {
      overwrite: !preferences.offline && preferences.settings.revision > 0,
    }),
    initUserKeybindings(
      initialContent("keybindings", preferences.keybindings),
      {
        overwrite: !preferences.offline && preferences.keybindings.revision > 0,
      },
    ),
  ]);

  while (!container.isConnected)
    await new Promise((r) => requestAnimationFrame(r));
  await initialize(
    buildServices(chat ? chat.chatServices() : {}, {
      remote: remoteState === "ready",
    }),
    container,
    workbenchOptions(
      { workspaceUri },
      LogLevel.Warning,
      remoteState === "ready" && named ? remoteOptions(named.sessionId) : {},
    ),
    { userHome: vscode.Uri.file("/") },
  );
  markServicesReady();

  await afterInitialize();
  if (remoteState === "starting" && named) showDevEnvironmentItem();
  if (remoteState === "ready" && named) {
    void import("./terminal/restoreRemoteTerminals")
      .then(({ restoreRemoteTerminals }) =>
        restoreRemoteTerminals(named.sessionId),
      )
      .catch((error: unknown) =>
        console.warn("Terminal recovery failed", error),
      );
  }
  if (named) {
    startSessionConnector(named.sessionId);
    startAgentDiagnostics(named.sessionId, WORKSPACE_SCHEME);
    await startAgentTerminals(named.sessionId);
    await startCheckpointTimeline(named.sessionId, WORKSPACE_SCHEME);
  }
  // In a dev environment the server's Git extension is the source control. Both extension hosts name a provider by the same
  // handle (`scm0`), so the workbench would refuse the second one: only one of the two can be registered.
  if (sessionFs && remoteState !== "ready")
    startSourceControl({
      api: sessionFs.api,
      workspaceScheme: WORKSPACE_SCHEME,
      baseScheme: BASE_SCHEME,
      subscribe: sessionFs.subscribe,
    });
  await startPreferenceSync(preferences);
  chat?.registerAgentParticipant();
  const core = registerCore();
  await core.getApi();
  registerOpenFolderCommands();
  (window as unknown as { __workbenchReadyMs: number }).__workbenchReadyMs =
    performance.now() - started;
  document.documentElement.dataset.workbench = "ready";
}
