import type { IWorkbenchConstructionOptions } from "@codingame/monaco-vscode-api";

/**
 * CodeSPY's product configuration. The bundled Code - OSS product carries Microsoft and GitHub
 * addresses (a Copilot sign-in, a voice service, a webview CDN, an extension gallery); each one is
 * emptied here so that nothing in the page can call another origin. The spike's network test fails on
 * any request that leaves the origin.
 */
export const productConfiguration: IWorkbenchConstructionOptions["productConfiguration"] = {
  nameShort: "CodeSPY",
  nameLong: "CodeSPY",
  applicationName: "codespy",
  dataFolderName: ".codespy",
  reportIssueUrl: "",
  extensionsGallery: undefined,
  defaultChatAgent: undefined,
  voiceWsUrl: undefined,
  webviewContentExternalBaseUrlTemplate: undefined,
  builtInExtensions: [],
  onboardingKeymaps: [],
  trustedExtensionAuthAccess: undefined,
};
