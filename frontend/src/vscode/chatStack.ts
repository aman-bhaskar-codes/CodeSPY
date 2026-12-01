import type { IEditorOverrideServices } from "@codingame/monaco-vscode-api";
import getAiServiceOverride from "@codingame/monaco-vscode-ai-service-override";
import { constObservable } from "@codingame/monaco-vscode-api/vscode/vs/base/common/observableInternal/observables/constObservable";
import { IMcpService } from "@codingame/monaco-vscode-api/vscode/vs/workbench/contrib/mcp/common/mcpTypes.service";
import getChatServiceOverride from "@codingame/monaco-vscode-chat-service-override";
import getCommentsServiceOverride from "@codingame/monaco-vscode-comments-service-override";
import getMultiDiffEditorServiceOverride from "@codingame/monaco-vscode-multi-diff-editor-service-override";
import { registerAgentParticipant } from "./agent/chatParticipant";

/**
 * The Chat stack (ADR 0011: kept out of the base download, about 1.4 MB brotli). It is loaded with a dynamic
 * import only when the Chat route is switched on; the agent itself is the React panel (V6b).
 */
export function chatServices(): IEditorOverrideServices {
  return {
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
        authenticationProvider: {
          id: "codespy",
          name: "CodeSPY",
          enterprise: true,
        },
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
      autostart: () =>
        constObservable({
          working: false,
          starting: [],
          serversRequiringInteraction: [],
        }),
      cancelAutostart() {},
      activateCollections: async () => {},
    },
  };
}

export { registerAgentParticipant };
