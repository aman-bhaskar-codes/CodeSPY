import type { IEditorOverrideServices } from "@codingame/monaco-vscode-api";
import getAccessibilityServiceOverride from "@codingame/monaco-vscode-accessibility-service-override";
import getConfigurationServiceOverride from "@codingame/monaco-vscode-configuration-service-override";
import getDialogsServiceOverride from "@codingame/monaco-vscode-dialogs-service-override";
import getEnvironmentServiceOverride from "@codingame/monaco-vscode-environment-service-override";
import getExtensionGalleryServiceOverride from "@codingame/monaco-vscode-extension-gallery-service-override";
import getExplorerServiceOverride from "@codingame/monaco-vscode-explorer-service-override";
import getExtensionServiceOverride from "@codingame/monaco-vscode-extensions-service-override";
import getFilesServiceOverride from "@codingame/monaco-vscode-files-service-override";
import getHostServiceOverride from "@codingame/monaco-vscode-host-service-override";
import getKeybindingsServiceOverride from "@codingame/monaco-vscode-keybindings-service-override";
import getLanguagesServiceOverride from "@codingame/monaco-vscode-languages-service-override";
import getLifecycleServiceOverride from "@codingame/monaco-vscode-lifecycle-service-override";
import getLogServiceOverride from "@codingame/monaco-vscode-log-service-override";
import getMarkersServiceOverride from "@codingame/monaco-vscode-markers-service-override";
import getModelServiceOverride from "@codingame/monaco-vscode-model-service-override";
import getNotificationsServiceOverride from "@codingame/monaco-vscode-notifications-service-override";
import getOutlineServiceOverride from "@codingame/monaco-vscode-outline-service-override";
import getOutputServiceOverride from "@codingame/monaco-vscode-output-service-override";
import getPreferencesServiceOverride from "@codingame/monaco-vscode-preferences-service-override";
import getQuickAccessServiceOverride from "@codingame/monaco-vscode-quickaccess-service-override";
import getRemoteAgentServiceOverride from "@codingame/monaco-vscode-remote-agent-service-override";
import getTaskServiceOverride from "@codingame/monaco-vscode-task-service-override";
import getScmServiceOverride from "@codingame/monaco-vscode-scm-service-override";
import getSearchServiceOverride from "@codingame/monaco-vscode-search-service-override";
import getSnippetsServiceOverride from "@codingame/monaco-vscode-snippets-service-override";
import getStorageServiceOverride from "@codingame/monaco-vscode-storage-service-override";
import getTerminalServiceOverride from "@codingame/monaco-vscode-terminal-service-override";
import getTextmateServiceOverride from "@codingame/monaco-vscode-textmate-service-override";
import getThemeServiceOverride from "@codingame/monaco-vscode-theme-service-override";
import getTimelineServiceOverride from "@codingame/monaco-vscode-timeline-service-override";
import getTitleBarServiceOverride from "@codingame/monaco-vscode-view-title-bar-service-override";
import getStatusBarServiceOverride from "@codingame/monaco-vscode-view-status-bar-service-override";
import getBannerServiceOverride from "@codingame/monaco-vscode-view-banner-service-override";
import getWalkThroughServiceOverride from "@codingame/monaco-vscode-walkthrough-service-override";
import getWelcomeServiceOverride from "@codingame/monaco-vscode-welcome-service-override";
import getWorkbenchServiceOverride from "@codingame/monaco-vscode-workbench-service-override";
import getWorkingCopyServiceOverride from "@codingame/monaco-vscode-working-copy-service-override";
import getWorkspaceTrustServiceOverride from "@codingame/monaco-vscode-workspace-trust-service-override";
import { databaseFactories } from "./storage";
import { CodeSpyTerminalBackend } from "./terminal/backend";

/**
 * The services the CodeSPY workbench loads (plan section 6). Debug, tasks, notebooks, remote agent,
 * authentication, testing and every AI service are deliberately not loaded.
 */
export function buildServices(
  extra: IEditorOverrideServices = {},
  options: { remote?: boolean } = {},
): IEditorOverrideServices {
  return {
    ...extra,
    ...getLogServiceOverride(),
    ...getExtensionServiceOverride({ enableWorkerExtensionHost: false }),
    ...getModelServiceOverride(),
    ...getNotificationsServiceOverride(),
    ...getDialogsServiceOverride(),
    ...getKeybindingsServiceOverride(),
    ...getTextmateServiceOverride(),
    ...getThemeServiceOverride(),
    ...getLanguagesServiceOverride(),
    ...getPreferencesServiceOverride(),
    ...getConfigurationServiceOverride(),
    ...getFilesServiceOverride(),
    ...getSearchServiceOverride(),
    ...getScmServiceOverride(),
    ...getOutputServiceOverride(),
    ...getMarkersServiceOverride(),
    ...getOutlineServiceOverride(),
    ...getTimelineServiceOverride(),
    ...getSnippetsServiceOverride(),
    // With a dev environment the terminal is VS Code's own, served by the remote server; without, ours over the WebSocket.
    ...(options.remote
      ? getTerminalServiceOverride()
      : getTerminalServiceOverride(new CodeSpyTerminalBackend())),
    ...getAccessibilityServiceOverride(),
    ...getStorageServiceOverride({
      fallbackOverride: { "workbench.activity.showAccounts": false },
      databaseFactories,
    }),
    ...getLifecycleServiceOverride(),
    ...getEnvironmentServiceOverride(),
    ...getHostServiceOverride(),
    ...getWorkspaceTrustServiceOverride(),
    ...getWorkingCopyServiceOverride(),
    ...getExplorerServiceOverride(),
    ...getExtensionGalleryServiceOverride({
      // With a dev environment the extension server is the VS Code server in the container (Node extensions install there);
      // without one only web extensions can run.
      webOnly: !options.remote,
      // Only Microsoft's marketplace signs packages. CodeSPY's gallery serves a curated list and checks each package instead.
      transformExtensionGalleryManifest: (manifest) =>
        manifest && {
          ...manifest,
          capabilities: {
            ...manifest.capabilities,
            signing: { allPublicRepositorySigned: false },
          },
        },
    }),
    ...getTitleBarServiceOverride(),
    ...getStatusBarServiceOverride(),
    ...getBannerServiceOverride(),
    ...getWalkThroughServiceOverride(),
    ...getWelcomeServiceOverride(),
    ...getWorkbenchServiceOverride(),
    // Tasks run in the remote server's terminal (the server registers every task type as supported), so only with a dev environment.
    ...(options.remote
      ? {
          // The server's built-in extensions (npm and tsc task providers, problem matchers, Git) are what makes tasks useful.
          ...getRemoteAgentServiceOverride({ scanRemoteExtensions: true }),
          ...getTaskServiceOverride(),
        }
      : {}),
    ...getQuickAccessServiceOverride({
      isKeybindingConfigurationVisible: () => true,
      shouldUseGlobalPicker: () => true,
    }),
  };
}
