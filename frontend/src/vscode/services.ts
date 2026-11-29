import type { IEditorOverrideServices } from "@codingame/monaco-vscode-api";
import getAccessibilityServiceOverride from "@codingame/monaco-vscode-accessibility-service-override";
import getAiServiceOverride from "@codingame/monaco-vscode-ai-service-override";
import { constObservable } from "@codingame/monaco-vscode-api/vscode/vs/base/common/observableInternal/observables/constObservable";
import { IMcpService } from "@codingame/monaco-vscode-api/vscode/vs/workbench/contrib/mcp/common/mcpTypes.service";
import getChatServiceOverride from "@codingame/monaco-vscode-chat-service-override";
import getCommentsServiceOverride from "@codingame/monaco-vscode-comments-service-override";
import getMultiDiffEditorServiceOverride from "@codingame/monaco-vscode-multi-diff-editor-service-override";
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
export function buildServices(): IEditorOverrideServices {
  return {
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
    ...getTerminalServiceOverride(new CodeSpyTerminalBackend()),
    ...getAccessibilityServiceOverride(),
    ...getStorageServiceOverride({
      fallbackOverride: { "workbench.activity.showAccounts": false },
      databaseFactories,
    }),
    ...getAiServiceOverride(),
    ...getCommentsServiceOverride(),
    ...getMultiDiffEditorServiceOverride(),
    // The chat service wants an entitlement object (it was written for a Copilot account). CodeSPY has
    // no such account, so a fixed local one switches the Chat view on; it is never sent anywhere.
    ...getChatServiceOverride({
      defaultAccount: {
        entitlementsData: {
          access_type_sku: "codespy",
          assigned_date: "n/a",
          can_signup_for_limited: false,
          copilot_plan: "enterprise",
          organization_login_list: [],
          analytics_tracking_id: "n/a",
          chat_enabled: true,
        },
        accountName: "codespy",
        authenticationProvider: { id: "codespy", name: "CodeSPY", enterprise: true },
        enterprise: true,
        sessionId: "codespy",
      },
    }),
    // The chat view asks for an MCP service that no override package provides. CodeSPY runs no MCP servers
    // in the browser, so this one reports "none" and does nothing.
    [IMcpService.toString()]: {
      _serviceBrand: undefined,
      servers: constObservable([]),
      enablementModel: {
        readEnabled: () => 2,
        readProfileEnabled: () => true,
        setEnabled() {},
        remove() {},
      },
      resetCaches() {},
      resetTrust() {},
      lazyCollectionState: constObservable({ state: 2, collections: [] }),
      autostart: () => constObservable({ working: false, starting: [], serversRequiringInteraction: [] }),
      cancelAutostart() {},
      activateCollections: async () => {},
    },
    ...getLifecycleServiceOverride(),
    ...getEnvironmentServiceOverride(),
    ...getHostServiceOverride(),
    ...getWorkspaceTrustServiceOverride(),
    ...getWorkingCopyServiceOverride(),
    ...getExplorerServiceOverride(),
    ...getExtensionGalleryServiceOverride({ webOnly: true }),
    ...getTitleBarServiceOverride(),
    ...getStatusBarServiceOverride(),
    ...getBannerServiceOverride(),
    ...getWalkThroughServiceOverride(),
    ...getWelcomeServiceOverride(),
    ...getWorkbenchServiceOverride(),
    ...getQuickAccessServiceOverride({
      isKeybindingConfigurationVisible: () => true,
      shouldUseGlobalPicker: () => true,
    }),
  };
}
