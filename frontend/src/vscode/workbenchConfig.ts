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

export function workbenchOptions(
  workspaceUri: NonNullable<
    IWorkbenchConstructionOptions["workspaceProvider"]
  >["workspace"],
  logLevel: number,
): IWorkbenchConstructionOptions {
  return {
    enableWorkspaceTrust: true,
    developmentOptions: { logLevel },
    productConfiguration,
    configurationDefaults,
    workspaceProvider: {
      trusted: true,
      async open() {
        return true;
      },
      workspace: workspaceUri,
    },
  };
}
