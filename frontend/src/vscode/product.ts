import type { IWorkbenchConstructionOptions } from "@codingame/monaco-vscode-api";

/**
 * CodeSPY's product configuration. The bundled Code - OSS product carries Microsoft and GitHub
 * addresses (a Copilot sign-in, a voice service, a webview CDN, an extension gallery); each one is
 * emptied here so that nothing in the page can call another origin. The spike's network test fails on
 * any request that leaves the origin.
 */
/**
 * CodeSPY's own extension gallery (curated tier), served by the API on the page's own origin so the page still calls nothing
 * else. Off unless the build sets VITE_CODESPY_GALLERY=1: the API only answers when it was started with its gallery enabled.
 */
function ownGallery(): NonNullable<
  IWorkbenchConstructionOptions["productConfiguration"]
>["extensionsGallery"] {
  if (
    import.meta.env.VITE_CODESPY_GALLERY !== "1" ||
    typeof location === "undefined"
  )
    return undefined;
  const base = `${location.origin}/api/v1/extensions/gallery`;
  return {
    serviceUrl: base,
    nlsBaseUrl: `${base}/nls`,
    resourceUrlTemplate: `${base}/r/{publisher}/{name}/{version}/{path}`,
    extensionUrlTemplate: `${base}/e/{publisher}/{name}/{version}`,
    controlUrl: `${base}/control`,
  };
}

export const productConfiguration: IWorkbenchConstructionOptions["productConfiguration"] =
  {
    nameShort: "CodeSPY",
    nameLong: "CodeSPY",
    applicationName: "codespy",
    dataFolderName: ".codespy",
    reportIssueUrl: "",
    extensionsGallery: ownGallery(),
    defaultChatAgent: undefined,
    voiceWsUrl: undefined,
    webviewContentExternalBaseUrlTemplate: undefined,
    builtInExtensions: [],
    onboardingKeymaps: [],
    trustedExtensionAuthAccess: undefined,
  };
