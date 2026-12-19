import type { IWorkbenchConstructionOptions } from "@codingame/monaco-vscode-api";
import { productConfiguration } from "./product";

/** Settings the product fixes for everyone before the person's own settings apply. */
export const configurationDefaults: Record<string, unknown> = {
  "window.title": "CodeSPY${separator}${dirty}${activeEditorShort}",
  "workbench.startupEditor": "none",
  "telemetry.telemetryLevel": "off",
  "workbench.colorTheme": "CodeSPY Dark",
  "workbench.productIconTheme": "codespy-icons",
  "workbench.iconTheme": "codespy-files",
  "update.mode": "none",
  "extensions.autoCheckUpdates": false,
  "files.hotExit": "off",
  "workbench.localHistory.enabled": false,
  "workbench.activity.showAccounts": false,
  "terminal.integrated.gpuAcceleration": "off",
  "terminal.integrated.scrollback": 10000,
  "terminal.integrated.defaultProfile.linux": "bash",
  "files.exclude": { "**/.codespy": true },
};

/**
 * Settings for a dev environment, where the server's own Git extension is active. Fetching in the background is on and
 * goes through the session's network mode (so it fails quietly when the network is off); sync asks first; smart commit
 * is off so that nothing is staged without the person choosing it; a repository is never looked for above the workspace.
 */
export const remoteConfigurationDefaults: Record<string, unknown> = {
  "security.workspace.trust.enabled": false,
  "git.autofetch": true,
  "git.autofetchPeriod": 3600,
  "git.confirmSync": true,
  "git.enableSmartCommit": false,
  "git.openRepositoryInParentFolders": "never",
};

export function workbenchOptions(
  workspaceUri: NonNullable<
    IWorkbenchConstructionOptions["workspaceProvider"]
  >["workspace"],
  logLevel: number,
  remote: Pick<
    IWorkbenchConstructionOptions,
    | "remoteAuthority"
    | "connectionToken"
    | "webSocketFactory"
    | "resourceUriProvider"
    | "resolveExternalUri"
    | "tunnelProvider"
  > = {},
): IWorkbenchConstructionOptions {
  return {
    ...remote,
    enableWorkspaceTrust: true,
    developmentOptions: { logLevel },
    productConfiguration,
    // In a dev environment the container is the isolation boundary, so the editor's own Restricted Mode (which would
    // switch off extensions and tasks for the remote folder) is off there.
    configurationDefaults: remote.remoteAuthority
      ? { ...configurationDefaults, ...remoteConfigurationDefaults }
      : configurationDefaults,
    workspaceProvider: {
      trusted: true,
      async open() {
        return true;
      },
      workspace: workspaceUri,
    },
  };
}
